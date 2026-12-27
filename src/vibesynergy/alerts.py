"""Alerts: tell the user in the portal and by email when something needs attention, each
kind on the channels chosen for it (Settings -> Alerts).

Checked every ALERT_MINUTES by the service. A message goes out when a measurement or the
system needs action. A complaint the athlete logged is not mailed, and neither is a red day
that only follows from that complaint. The same warning is not repeated the same day. A
login or a quiet source does get one note when it is back. One-off events (a failed job, a
finished history run) are sent once. The kinds are in KINDS.

Configuration under ``[alerts]``: ``enabled`` (default true), ``email_to`` and the
``plan_conflict_*`` thresholds (``query.plan_conflict``, #110), sent through
the generic mailer (``[mail]``, see ``vibesynergy.mailer``). Nothing secret is in the config
file. Which kinds go to the portal and which by email is a portal preference
(``alert_routes``).
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy import i18n, mailer
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.text import clip
from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.portal import prefs
from vibesynergy.query import dashboard, workouts
from vibesynergy.store.schema import history_fill

log = logging.getLogger(__name__)

ALERT_MINUTES = 15
SECRETS = "alerts"
STATE = "state"
ADVICE_STATE = "advice_events"  # portal notices for a changed advice, kept apart from STATE
ADVICE_KEPT = 10
ADVICE_TEXT_LIMIT = 300  # a portal notice for an advice: its title and short text
CHECKED = "_checked_at"  # in the state: when the previous check ran
RECENT = "_recent"  # in the state: the latest one-off events, for the portal
SENT = "_sent"  # when a one-off, or an advice alert, was last mailed (ISO, or ISO|level)
DELIVERIES = "_deliveries"  # external outcomes, by channel and alert episode
EPISODE = "_episode"  # monotonically increasing identity for each new alert episode
RESOLVED = "_resolved"  # in the state: alerts that ended, kept for a week (#224)
SELF = "_self"  # in the state: what the athlete resolved himself, by alert key or kind (#224)
RESOLVED_DAYS = 7
RESOLVED_KEPT = 50
SELF_HOURS = 24  # an athlete's action only counts for the alert ending soon after it
DEDUPE_HOURS = 24
LABEL = {"stop": "STOP", "warn": "Attention", "info": "Note"}
# Health warnings: ending them adds nothing new, and the same line waits a day.
ADVICE_KINDS = frozenset({"injury", "health"})
# A red day is mailed only when one of these fired. The others are notes the athlete typed.
MEASURED_RED = frozenset({"hrv_rhr", "deep_fatigue"})
_RANK = {"info": 0, "warn": 1, "stop": 2}
_VOLATILE = re.compile(r"\d+(?:[.,]\d+)?")
_NOTE_EXCERPT = 300


CHANNELS = ("portal", "email", "push")
ALL: list[str] = list(CHANNELS)
# kind -> (what it is, the channels it goes to until chosen otherwise)
KINDS: dict[str, tuple[str, list[str]]] = {
    "injury": ("Injury warning flags (pain that changes how you move, …)", ALL),
    "health": ("Recovery and training warnings (a red day, low HRV, heavy load)", ALL),
    "login": ("A login that stopped working", ALL),
    "silent": ("A source that stopped syncing", ALL),
    "job": ("A sync job that failed", ALL),
    "history": ("A history run finished or got stuck", ["portal", "email"]),
    "import": ("An account export import finished or failed", ["portal", "email"]),
    "daily_coach": ("Messages from your AI coach", ["portal", "push"]),
    # A new or changed daily advice from the AI coach (#90): a new day's advice, or another
    # colour, a stricter safety level or a session decision (#147, advice_view.notable).
    # No mail by default (the maintainer, 18-11-2026).
    "advice": ("A new or changed daily advice from your AI coach", ["portal", "push"]),
    "token": ("A coach token is about to expire", ["portal", "email"]),
    # Another app keeps overwriting the plan in intervals.icu, Garmin or the calendar (#110).
    "plan_conflict": ("Another app keeps overwriting your plan", ALL),
    # A planned workout that did not reach Garmin: at the top until it is solved.
    "garmin_delivery": ("A workout that did not reach your Garmin", ["portal"]),
    # A RunSynergy group training to adopt as a workout, with its day (#113).
    "group_training": ("A group training from RunSynergy to adopt", ["portal", "push"]),
    # A revision of the season plan, applied at once (#229): what changed and why, with undo.
    "plan_revision": ("Your plan was revised", ["portal", "push"]),
    # A coaching text changed without approval, grounded (#236): what, why, with undo.
    "kb_change": ("A coaching text was changed", ["portal", "push"]),
}
# Kinds whose end is no news: the athlete handled it himself.
QUIET_END = frozenset({"group_training"})
# The AI app that has full AI mode is away (#844): one message, and none when it is back.
FULL_AI_AWAY = "full-ai:away"
RECENT_KEPT = 20  # one-off events kept for the portal's list


@dataclass(frozen=True)
class Alert:
    key: str  # stable: the same problem keeps its key while it lasts
    level: str  # stop | warn | info
    text: str
    link: str = ""
    event: bool = False  # a one-off (a failed job): sent once, never "resolved"
    kind: str = "health"
    dedupe: str = ""  # events with the same value are sent at most once per DEDUPE_HOURS
    detail: str = ""
    external: bool = True  # email; a logged complaint stays on the portal only
    rich: dict | None = None  # a coach note's parts for the HTML mail
    entry_id: int | None = None  # the stored coach entry a coach note comes from (#115)
    excerpt: str = ""  # the part of that entry's text the alert shows
    msg: dict | None = (
        None  # the text as English key and values: shown again in the page's language
    )


def _plain_error(error: str) -> str:
    """The error without exception class names and tracebacks: what is wrong, in one line."""
    error = error.strip().splitlines()[-1] if error.strip() else ""
    error = re.sub(r"\b(?:[A-Za-z_][\w.]*(?:Error|Exception|Limited)):\s*", "", error)
    return re.sub(r"\s+", " ", error).strip()


def _job_alert(job: dict[str, Any], tr: i18n.Translator) -> Alert:
    payload = job["payload"]
    raw_error = str(job["last_error"] or "")
    error = _plain_error(raw_error)
    dataset = payload.get("dataset") or ""
    calendar = payload.get("source") == "caldav"
    login = bool(
        re.search(
            r"login|sign.?in|token|unauthori[sz]ed|401|403|credentials|password|expired|reauth",
            raw_error,
            re.I,
        )
    )
    network = bool(
        re.search(
            r"network|connect|timeout|timed out|unreachable|temporar|50[234]", raw_error, re.I
        )
    )
    if calendar and login:
        text = tr("Your calendar couldn't be read. Sign in again in Settings → Sources → Calendar.")
    elif calendar and network:
        text = tr("Your calendar couldn't be read. Try again later.")
    elif calendar:
        text = tr(
            "Your calendar couldn't be read. "
            "Check Settings → Sources → Calendar or try again later."
        )
    elif login:
        text = tr("Your data couldn't be updated. Sign in again in Settings → Sources.")
    elif network:
        text = tr("Your data couldn't be updated. Try again later.")
    else:
        text = tr("Your data couldn't be updated. Check Settings → Sources or try again later.")
    normalized = re.sub(r"\d+", "#", error.lower())
    signature = f"{payload.get('source')}|{dataset}|{normalized}"
    source = payload.get("source") or "unknown"
    link = "#/settings/calendar" if calendar else "#/settings/data/sources"
    sig_hash = hashlib.sha256(signature.encode()).hexdigest()[:12]
    return Alert(
        f"job-source:{source}:{sig_hash}",
        "warn",
        text,
        link,
        event=True,
        kind="job",
        dedupe=signature,
        detail=error[:500],
    )


def routes(settings: Any) -> dict[str, list[str]]:
    """Channels per kind: the defaults, overridden by the choices in the preferences."""
    chosen = prefs.load(settings.data_dir).get("alert_routes") or {}
    # A channel that no longer exists (WhatsApp, until 31-10-2026) is skipped.
    return {
        kind: [c for c in chosen.get(kind, default) if c in CHANNELS]
        for kind, (_, default) in KINDS.items()
    }


def _kind(item: dict[str, str]) -> str:
    if item["area"] == "injury":
        return "injury"
    if item["area"] == "system":
        return "login" if "login" in item["message"] else "silent"
    return "health"


def _rank(level: str) -> int:
    return _RANK.get(level, 1)


def _alert_key(area: str, message: str) -> str:
    """One open problem. A changing count (hours, days, bpm) is not a new problem."""
    head = message.split(":", 1)[0]
    return f"{area}:{_VOLATILE.sub('#', head)}"


def _identity(key: str) -> str:
    return _VOLATILE.sub("#", key)


def _sent_moment(value: str) -> datetime:
    return datetime.fromisoformat(value.split("|", 1)[0])


def _sent_level(value: str) -> str:
    return value.split("|", 1)[1] if "|" in value else "warn"


def _pushes(alert: Alert) -> bool:
    """Email. A complaint the athlete logged is not news; the portal still lists it."""
    return alert.kind != "injury" and alert.external


def _advice_repeat(alert: Alert, sent_at: dict[str, str]) -> bool:
    """This recovery line was already mailed, and it did not get stricter."""
    if alert.event or alert.kind not in ADVICE_KINDS:
        return False
    raw = sent_at.get(alert.key)
    if not raw:
        return False
    return _rank(alert.level) <= _rank(_sent_level(raw))


def _held(key: str, hold: frozenset[str]) -> bool:
    """A failed reading is not an all-clear. Keep the previous open alerts."""
    if "verdict" in hold and key.startswith("verdict:"):
        return True
    if key == FULL_AI_AWAY:
        return "full_ai" in hold
    if key == "garmin_delivery":
        return "garmin_delivery" in hold
    return "attention" in hold and not key.startswith(("verdict:", "history:", "token:"))


def _fill_id(key: str) -> str | None:
    parts = key.split(":")
    if len(parts) >= 3 and parts[0] == "history":
        return parts[1]
    return None


def _measured_red(verdict: dict) -> bool:
    """The red day comes from a reading the athlete did not enter (HRV, resting HR, fatigue)."""
    return bool(set(verdict.get("rules") or []) & MEASURED_RED)


def _red_notice(verdict: dict, *, measured: bool) -> str:
    """The action for a red day. A measurement can add one reason; a logged complaint does not."""
    advice = " ".join(str(verdict.get("advice") or verdict.get("headline") or "").split())
    if not advice or not measured:
        return advice
    caveat = ""
    for item in verdict.get("signals") or []:
        if item.get("rule") not in MEASURED_RED:
            continue
        words = " ".join(str(item.get("text") or "").split()).strip(" .!?")
        if words:
            caveat = words[:1].upper() + words[1:]
            break
    if not caveat:
        return advice
    if advice[-1] not in ".!?":
        advice += "."
    return f"{advice} {caveat}."


def _unique(lines: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        key = " ".join(line.split()).casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(line)
    return out


def _note_excerpt(note: str) -> str:
    """One line of the coach note for the alert title. The mail still carries the full note."""
    compact = " ".join(note.split())
    if len(compact) <= _NOTE_EXCERPT:
        return compact
    return compact[: _NOTE_EXCERPT - 1].rstrip() + "…"


def _new_mail_lines(records: list[dict], portal: Any = None) -> list[str]:
    """Warning text collapses when it repeats. Each coach note stays, even with the same words.
    ``portal`` (``page -> address``): with more than one record, each coach note carries
    the link to its own entry (#115), as the footer only links one page."""
    lines: list[str] = []
    seen: set[str] = set()
    for record in records:
        line = f"{LABEL[record['level']]}: {record['text']}"
        detail = str(record.get("detail") or "").strip()
        coach_note = record.get("kind") == "daily_coach"
        # A job's detail is the raw error. A coach note's detail is the message itself:
        # shown once, without the label and excerpt in front.
        if coach_note and detail:
            line = detail
        link = str(record.get("link") or "")
        if coach_note and portal and len(records) > 1 and link.startswith("#/coach/report/"):
            address = portal(link)
            if address:
                line = f"{line}\n{address}"
        key = str(record.get("id") or line) if coach_note else " ".join(line.split()).casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        lines.append(line)
    return lines


def _headline(text: str, limit: int = 70) -> str:
    """The first clause of a note, cut at a word, for a mail subject."""
    compact = " ".join(text.split())
    for stop in (" (", ". ", "; "):
        if stop in compact:
            compact = compact.split(stop, 1)[0]
    if len(compact) > limit and ", " in compact:
        # "Je rusthartslag ligt 5 bpm boven je gebruikelijke, vaak een vroeg teken …":
        # the part before the comma reads as a whole sentence, a cut with "…" does not.
        head = compact.split(", ", 1)[0]
        if 25 <= len(head) <= limit:
            return head
    if len(compact) <= limit:
        return compact
    cut = compact[: limit - 1].rsplit(" ", 1)[0]
    return cut.rstrip(" ,:;") + "…"


def _subject(records: list[dict]) -> str:
    first = records[0]
    if all(r.get("kind") == "daily_coach" for r in records):
        return f"VibeSynergy coach: {_headline(str(first.get('detail') or first['text']))}"
    return f"VibeSynergy: {_headline(first['text'])}"


def _push_url(records: list[dict]) -> str:
    """Where a tapped push opens: the page all its records are about, else the Inbox."""
    links = {str(record.get("link") or "") for record in records}
    if len(links) == 1:
        link = links.pop()
        if link.startswith("#/"):
            return f"/{link}"
    if records and all(record.get("kind") == "daily_coach" for record in records):
        return "/#/coach"
    return "/#/inbox"


def _mail_footer_link(records: list[dict]) -> str:
    if records and all(record.get("kind") == "daily_coach" for record in records):
        # One coach note links to exactly that entry (#115); more than one to the feed.
        if len(records) == 1 and records[0].get("link", "").startswith("#/coach/report/"):
            return records[0]["link"]
        return "#/coach"
    return "#/dashboard"


class Collected(list):
    """The alerts that hold now. ``hold`` names readings that failed, so those stay open."""

    hold: frozenset[str]

    def __init__(
        self, items: list[Alert] | None = None, hold: frozenset[str] = frozenset()
    ) -> None:
        super().__init__(items or [])
        self.hold = hold


def collect(rt: Any, today: date, since: datetime | None = None) -> list[Alert]:
    """The alerts that hold right now, plus jobs that failed after ``since`` (the previous
    check; none on the first check, so old failures don't alert)."""
    settings = rt.settings
    data = dashboard.dashboard(
        rt.engine,
        today,
        timezone=settings.timezone,
        athlete=settings.athlete,
        sources=rt.registry.enabled_ids(),
        gear=workouts.gear(rt.engine, rt.raw, today)["gear"],
        tr=i18n.for_settings(settings),
        rt=rt,
    )
    if data.get("onboarding"):
        return Collected()
    attention_raw = data.get("attention")
    verdict = data.get("verdict") or {}
    hold: set[str] = set()
    if isinstance(attention_raw, dict):
        hold.add("attention")
        attention: list = []
    else:
        attention = attention_raw or []
    if isinstance(verdict, dict) and verdict.get("error") == "unavailable":
        hold.add("verdict")
    chosen: dict[str, Alert] = {}
    for item in attention:
        if item["level"] not in ("stop", "warn") and item["area"] != "system":
            continue
        level = "stop" if item["level"] == "stop" else "warn"
        key = _alert_key(item["area"], item["message"])
        kind = _kind(item)
        alert = Alert(
            key,
            level,
            item["message"],
            item.get("link", ""),
            kind=kind,
            external=kind != "injury",
            msg=item["message"].message() if isinstance(item["message"], i18n.Text) else None,
        )
        previous = chosen.get(key)
        if previous is None or _rank(level) > _rank(previous.level):
            chosen[key] = alert
    out: list[Alert] = list(chosen.values())
    # The red day is the advice every view shows (#89): the AI's when it is valid, else
    # the rules'. Whether a reading (not his own complaint) made it red is the rules'.
    advice = data.get("advice") or verdict
    if isinstance(advice, dict) and advice.get("error") == "unavailable":
        hold.add("verdict")
    if "verdict" not in hold and isinstance(advice, dict) and advice.get("level") == "red":
        measured = _measured_red(verdict) if isinstance(verdict, dict) else False
        text = _red_notice({**verdict, "advice": advice.get("advice")}, measured=measured)
        if text:
            # His own complaint already says why. Mail only when a reading adds a reason.
            out.append(Alert("verdict:red", "warn", text, "#/dashboard", external=measured))
    for job in rt.jobs.recent(status="dead", limit=20) if since else []:
        error = str(job["last_error"] or "")
        if not job["finished_at"] or job["finished_at"] <= since or "RateLimited" in error:
            continue  # older, or a rate limit (those wait for the reset by themselves)
        source = job["payload"].get("source")
        if source not in rt.registry.enabled_ids() or not rt.registry.get(source).configured():
            continue
        out.append(_job_alert(job, i18n.for_settings(settings)))
    out += _history(rt, since)
    # The contact window (#119): an AI coach's messages wait while it is closed.
    from vibesynergy.coach_runner import contact

    out += _daily(rt, contact.coach_since(rt, since))
    out += _expiring_tokens(rt)
    out += _plan_conflicts(rt)
    try:
        out += _garmin_delivery(rt, today)
    except Exception:  # an alert check never breaks the others; an open one stays open
        log.warning("checking the workouts on Garmin failed", exc_info=True)
        hold.add("garmin_delivery")
    out += _plan_revisions(rt, since)
    out += _kb_changes(rt, since)
    out += _group_trainings(rt, today)
    if contact.allowed(rt):
        out += _full_ai_away(rt)
    else:
        hold.add("full_ai")  # a message about the AI coach: it starts and ends in the window
    return Collected(out, frozenset(hold))


# An alert's identity ignores digits (``_identity``); a session id keeps its own this way.
_LETTERS = str.maketrans("0123456789", "ghijklmnop")


def group_training_text(proposal: dict[str, Any], tr: Any) -> str:
    """The notice for one RunSynergy workout to adopt: its day first, then what else the
    plan has that day (#113)."""
    from vibesynergy.query import group_training

    text = tr(
        "Group training from RunSynergy on {when}: a workout for your Training geven session "
        "is ready to adopt.",
        when=group_training.when(proposal, tr.lang),
    )
    others = [str(s.get("name") or "") for s in proposal.get("same_day") or []]
    if others:
        text += " " + tr("That day your plan also has {names}.", names=", ".join(others))
    return text


def _group_trainings(rt: Any, today: date) -> list[Alert]:
    """One open notice per RunSynergy workout that waits to be adopted, until its day has
    passed. Adopting it ends the notice without another message."""
    from vibesynergy.core.timeutil import local_now
    from vibesynergy.query import group_training

    try:
        found = group_training.proposals(
            rt.engine, today, today + timedelta(days=7), now=local_now(rt.settings.timezone)
        )
    except Exception:  # an alert check never breaks the others
        log.warning("reading the RunSynergy proposals failed", exc_info=True)
        return []
    tr = i18n.for_settings(rt.settings)
    return [
        Alert(
            f"group_training:{str(p['session_id']).translate(_LETTERS)}",
            "info",
            group_training_text(p, tr),
            "#/inbox",
            kind="group_training",
        )
        for p in sorted(found.values(), key=lambda p: p["date"])
        if p["state"] == "proposed" and not p["past"]
    ]


def _plan_conflicts(rt: Any) -> list[Alert]:
    """One open alert per mirror another app keeps overwriting (#110). It gets stricter
    (and is sent again) when VibeSynergy stops putting the plan back; it ends when the
    mirror is quiet again."""
    from vibesynergy.query import plan_conflict

    try:
        found = plan_conflict.status(rt.engine, plan_conflict.limits(rt.settings))
    except Exception:  # an alert check never breaks the others
        log.warning("reading the plan conflicts failed", exc_info=True)
        return []
    tr = i18n.for_settings(rt.settings)
    return [
        Alert(
            f"plan_conflict:{item['mirror']}",
            "stop" if item["held"] else "warn",
            plan_conflict.alert_text(item, tr, rt.settings.timezone),
            "#/inbox",
            kind="plan_conflict",
        )
        for item in found
    ]


def _garmin_delivery(rt: Any, today: date) -> list[Alert]:
    """One open alert while planned workouts do not reach Garmin; it ends when they did."""
    from vibesynergy.query import garmin_strength, horizon

    if not garmin_strength.garmin_connected(rt):
        return []
    found = horizon.status(rt.engine, today, *dashboard._horizon_args(rt))
    wrong = horizon.delivery_problems(found)
    if not wrong:
        return []
    tr = i18n.for_settings(rt.settings)
    first = {"title": wrong[0]["title"], "day": dashboard._shown_day(wrong[0]["date"])}
    if len(wrong) == 1:
        text = tr("Not right on your Garmin: {title} ({day}). See why and try again.", **first)
    else:
        text = tr(
            "{n} workouts are not right on your Garmin, first {title} ({day}). "
            "See why and try again.",
            n=len(wrong),
            **first,
        )
    return [
        Alert(
            "garmin_delivery",
            "warn",
            text,
            "#/schedule?view=week",
            kind="garmin_delivery",
            msg=text.message() if isinstance(text, i18n.Text) else None,
        )
    ]


# Where a mobility session goes (#126), as the notice says it.
MOBILITY_PLACEMENTS = {
    "after_easy": "after an easy session",
    "rest_day": "on a rest day",
    "before_run": "before a run",
}
# Where a core and stability session goes (#250), as the notice says it.
CORE_PLACEMENTS = {
    "after_easy": "after an easy session",
    "rest_day": "on a rest day",
    "with_strength": "after a strength session",
}


def _placement_words(flag: dict[str, Any], table: dict[str, str], tr: Any) -> str:
    """Where mobility or core goes, as the notice says it: fixed days and/or one or more
    placements combined (#268)."""
    value = flag.get("placement")
    found = value if isinstance(value, list) else [value] if value else []
    words = [tr(table[p]) for p in found if p in table]
    if flag.get("days"):
        words.insert(0, tr("on fixed days"))
    return ", ".join(words)


def plan_revision_text(revision: dict[str, Any], tr: Any) -> str:
    """The notice for one applied plan revision (#229): "Schema herzien: …" with its reason,
    and what it must say about itself."""
    reason = _headline(str(revision.get("reason") or "").split("\n")[0], 160)
    text = tr("Plan revised: {reason}", reason=reason)
    asked = " ".join(str((revision.get("cause") or {}).get("request") or "").split())
    if asked:
        # A change the athlete asked the AI coach for (#245): his words, quoted.
        if len(asked) > 160:
            asked = asked[:159].rsplit(" ", 1)[0] + "…"
        text += " " + tr('You asked: "{words}".', words=asked)
    kinds = {f.get("kind") for f in revision.get("flags") or []}
    if "large_beyond_horizon" in kinds:
        text += " " + tr("Large change beyond the horizon.")
    if "no_clear_cause" in kinds:
        text += " " + tr("No clear cause.")
    if "incomplete" in kinds:
        # A week the builder could not make complete (#268): named in the revision. Hours
        # the sessions cannot hold ("limits") need nothing done: no alarm for them (#290 F34).
        text += " " + tr(
            "Not every week could be made complete; the revision names what is missing."
        )
    for flag in revision.get("flags") or []:
        if flag.get("kind") == "mobility":
            # Mobility values from the method, named so they can be changed (#126).
            text += " " + tr(
                "Mobility: {n} a week, {minutes} minutes, {placement}. You can change this "
                "in the plan builder.",
                n=flag.get("per_week"),
                minutes=flag.get("minutes"),
                placement=_placement_words(flag, MOBILITY_PLACEMENTS, tr),
            )
            continue
        if flag.get("kind") == "core":
            # Core values from the method, named so they can be changed (#250).
            text += " " + tr(
                "Core and stability: {n} a week, {minutes} minutes, {placement}. You can "
                "change this in the plan builder.",
                n=flag.get("per_week"),
                minutes=flag.get("minutes"),
                placement=_placement_words(flag, CORE_PLACEMENTS, tr),
            )
            continue
        if flag.get("kind") != "setting":
            continue
        if flag.get("setting") == "taper_weeks":
            # The chosen setting and what was done instead, named (#229 phase 3).
            text += " " + tr(
                "Your chosen taper of {chosen} weeks did not fit before {race}: {used} weeks "
                "instead.",
                chosen=flag.get("chosen"),
                race=flag.get("race") or "",
                used=flag.get("used"),
            )
        else:
            text += " " + tr("A setting you chose did not fit; see what was done instead.")
    return text + " " + tr("You can undo it or comment on it.")


def _plan_revisions(rt: Any, since: datetime | None) -> list[Alert]:
    """A plan revision applied since the previous check: a one-off notice (#229). The link
    opens the season overview, where the revision has its per-week before and after, undo
    and comments (phase 4)."""
    if not since:
        return []
    from vibesynergy.coach_runner import contact
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import plan_revision

    # A revision the AI coach made (the replan task, #229 phase 3) is a message from the AI
    # coach: it waits for the contact window (#119), like its other messages. The dedupe
    # keeps one that was already sent from going out again when the window reopens.
    coach_since = contact.coach_since(rt, since)
    try:
        found = plan_revision.applied_since(rt.engine, min(since, coach_since or since))
    except Exception:  # an alert check never breaks the others
        log.warning("reading the plan revisions failed", exc_info=True)
        return []
    tr = i18n.for_settings(rt.settings)
    out = []
    for r in found:
        if (r.get("cause") or {}).get("kind") == "plan_review":
            continue  # a corrected text, or a proposal the athlete just approved himself
        if r.get("author") == RUNNER_AUTHOR:
            if coach_since is None or r["created_at"] <= coach_since:
                continue
        elif r["created_at"] <= since:
            continue
        key = f"plan_revision:{str(r['id']).translate(_LETTERS)}"
        out.append(
            Alert(
                key,
                "info",
                plan_revision_text(r, tr),
                plan_revision.revision_link(r["id"]),
                event=True,
                kind="plan_revision",
                dedupe=key,
            )
        )
    return out


def kb_change_text(change: dict[str, Any], tr: Any) -> str:
    """The notice for one grounded KB change (#236): "Kennisbank aangepast: …", why, and on
    what it rests."""
    title = _headline(str(change.get("title") or ""), 80)
    text = tr("Knowledge base changed: {title}.", title=title)
    reason = _headline(" ".join(str(change.get("reason") or "").split()), 160)
    if reason:
        text += " " + reason
    grounds = change.get("grounds") or {}
    basis = grounds.get("basis") or {}
    if grounds.get("requested_by_athlete"):
        text += " " + tr("You asked for it.")
    elif basis.get("kind") == "source":
        text += " " + tr("Based on a source in the knowledge base.")
    elif basis.get("kind") == "own_data":
        text += " " + tr(
            "Based on your own data: {metric}, {period}.",
            metric=basis.get("metric") or "",
            period=basis.get("period") or "",
        )
    elif basis.get("kind") == "settings":
        text += " " + tr("Based on your setting: {setting}.", setting=basis.get("setting") or "")
    return text + " " + tr("You can undo it or comment on it.")


def _kb_changes(rt: Any, since: datetime | None) -> list[Alert]:
    """A grounded KB change applied since the previous check: a one-off notice (#236),
    like a plan revision's; the AI coach's own waits for the contact window."""
    if not since:
        return []
    from vibesynergy.coach_runner import contact
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import knowledge

    coach_since = contact.coach_since(rt, since)
    try:
        found = knowledge.kb_changes_since(rt.engine, min(since, coach_since or since))
    except Exception:  # an alert check never breaks the others
        log.warning("reading the knowledge-base changes failed", exc_info=True)
        return []
    tr = i18n.for_settings(rt.settings)
    out = []
    for change in found:
        if change.get("author") == RUNNER_AUTHOR:
            if coach_since is None or change["created_at"] <= coach_since:
                continue
        elif change["created_at"] <= since:
            continue
        key = f"kb_change:{str(change['id']).translate(_LETTERS)}"
        article = change.get("article")
        link = f"#/kb/article/{article}" if article else "#/kb/changes"
        out.append(
            Alert(
                key,
                "info",
                kb_change_text(change, tr),
                link,
                event=True,
                kind="kb_change",
                dedupe=key,
            )
        )
    return out


def _expiring_tokens(rt: Any) -> list[Alert]:
    """Portal and email warning during the 7 days before a coach token expires."""
    from sqlalchemy import select

    from vibesynergy.core.user_datetime import format_user_day_time
    from vibesynergy.store.schema import mcp_pat

    now = utc_now()
    horizon = now + timedelta(days=7)
    tr = i18n.for_settings(rt.settings)
    out: list[Alert] = []
    with rt.engine.connect() as conn:
        rows = conn.execute(select(mcp_pat)).all()
    for row in rows:
        if row.revoked_at is not None or row.expires_at is None:
            continue
        if not (now < row.expires_at <= horizon):
            continue
        name = row.display_name or row.name
        when = format_user_day_time(row.expires_at, tr.lang)
        text = tr(
            "{name} expires on {when}. Make a new token in Settings → Sharing → Coach apps.",
            name=name,
            when=when,
        )
        out.append(
            Alert(
                f"token:{row.id}",
                "info",
                text,
                "#/settings/sharing",
                kind="token",
            )
        )
    return out


def _history(rt: Any, since: datetime | None) -> list[Alert]:
    """A stuck run is open until it moves on; a finished or failed one is an event."""
    history_link = "#/settings/data/history"
    with rt.engine.connect() as conn:
        fills = [dict(r._mapping) for r in conn.execute(select(history_fill))]
    out = []
    for f in fills:
        kind = "import" if f["method"] == "archive" else "history"
        what = f"{f['source'].title()} {'export import' if kind == 'import' else 'history run'}"
        if f["status"] == "stuck":
            text = f"{what} is stuck: {f['message'] or f['last_error'] or 'no progress'}"
            out.append(Alert(f"history:{f['id']}:stuck", "warn", text, history_link, kind=kind))
        finished = f["finished_at"]
        if since and finished and _aware(finished) > since and f["status"] in ("done", "failed"):
            state = "finished" if f["status"] == "done" else f"failed: {f['last_error'] or ''}"
            text = f"{what} {state}".strip()
            level = "info" if f["status"] == "done" else "warn"
            key = f"history:{f['id']}:{f['status']}"
            out.append(Alert(key, level, text[:200], history_link, event=True, kind=kind))
    return out


def _full_ai_away(rt: Any) -> list[Alert]:
    """The connected AI app that has full AI mode (#844) is gone or silent. The AI coach
    inside VibeSynergy has its own notices (a failed run, the budget)."""
    from vibesynergy.coach_runner import full_ai
    from vibesynergy.coach_runner import settings as runner_settings

    cfg = runner_settings.load(rt)
    if not full_ai.held_by_app(cfg.full_ai):
        return []
    if full_ai.status(rt, cfg)["reason"] not in ("silent", "disconnected"):
        return []
    text = i18n.for_settings(rt.settings)(
        "Your AI coach has not been active for a while. Until it is back you get the advice of "
        "the fixed rules. Check your AI app, or switch full AI mode off."
    )
    return [Alert(FULL_AI_AWAY, "warn", text, "#/coach/settings", kind="daily_coach")]


def _daily(rt: Any, since: datetime | None) -> list[Alert]:
    """A new morning note from a coach. This reads the coach feed, not internal reviews:
    the alert is the note itself, not a generated review."""
    if not since:
        return []
    from vibesynergy.query.coach_retract import not_retracted
    from vibesynergy.store.schema import coach_decision_log

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(
                coach_decision_log.c.id,
                coach_decision_log.c.at,
                coach_decision_log.c.text,
                coach_decision_log.c.meta,
            )
            .where(
                coach_decision_log.c.entry_type == "morning",
                coach_decision_log.c.at > since,
                not_retracted(),
            )
            .order_by(coach_decision_log.c.id)
        ).all()
        from vibesynergy.store.schema import coach_run

        # A note the API coach runner wrote has its own report mail: not twice.
        by_runner = {
            entry
            for (entry,) in conn.execute(
                select(coach_run.c.entry_id).where(coach_run.c.entry_id.is_not(None))
            )
        }
    # An advisory AI coach's entry is a second opinion (#118), never the daily advice: it
    # is shown with the advice in the portal and is not sent as a message. A daily advice
    # version from an AI coach over MCP has the day's advice notice (#115,
    # ``daily_advice.announce``), linked to that version: not a second message.
    from vibesynergy.query import daily_advice

    rows = [
        r
        for r in rows
        if r[0] not in by_runner
        and ((r[3] or {}).get("harness") or {}).get("role") != "advisory"
        and not (
            ((r[3] or {}).get("harness") or {}).get("target")
            and daily_advice.ai_safety(r[3]) is not None
        )
    ]
    tr = i18n.for_settings(rt.settings)
    heading = tr("Messages from your AI coach")
    notes = []
    for ident, _at, note, meta in rows:
        raw = str(note or "").strip()
        if not raw:
            continue
        lines = _session_lines((meta or {}).get("sessions"), tr)
        if lines:
            raw = raw + "\n\n" + "\n".join(lines)
        notes.append(
            Alert(
                f"coach:{ident}",
                "info",
                f"{heading}: {_note_excerpt(raw)}",
                f"#/coach/report/{int(ident)}",
                event=True,
                kind="daily_coach",
                dedupe=str(ident),
                detail=raw,
                entry_id=int(ident),
                excerpt=_note_excerpt(str(note or "").strip()).removesuffix("…"),
                rich={
                    "text": str(note or "").strip(),
                    "sessions": (meta or {}).get("sessions") or [],
                    "details": (meta or {}).get("details") or "",
                },
            )
        )
    return notes


# The coach's verdict per session in the mail: the same words as the Coach page,
# with a plain-text mark instead of the coloured chip.
SESSION_MARKS = {
    "keep": ("✓", "Keep"),
    "adjust": ("~", "Adjust"),
    "skip": ("-", "Skip"),
    "done": ("✓", "Done"),
    "missed": ("!", "Missed"),
    "proposal": ("?", "Proposal"),
}


def _session_lines(sessions: Any, tr: Any) -> list[str]:
    out = []
    for item in sessions if isinstance(sessions, list) else []:
        if not isinstance(item, dict) or item.get("decision") not in SESSION_MARKS:
            continue
        mark, label = SESSION_MARKS[item["decision"]]
        note = f" ({item['note']})" if item.get("note") else ""
        out.append(f"{mark} {tr(label)}: {item.get('title', '')}{note}")
    return out


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


MIRROR_WORDS = {"intervals": "intervals.icu", "garmin": "Garmin", "calendar": "your calendar"}


def _head(previous: dict[str, Any]) -> str:
    """The part before the first colon of an alert's text: the source or subject it names."""
    return str(previous.get("text", "")).split(":", 1)[0].strip()


def alert_title(previous: dict[str, Any]) -> str:
    """What the alert was, in a few words (never its full text or its instruction)."""
    return _headline(str(previous.get("text", "")))


def resolved_text(previous: dict[str, Any], tr: Any, *, by: str = "self") -> str:
    """One short sentence for an alert that ended: what is fine again and, where known, why.
    It never repeats the original text, so an old instruction cannot come back (#224).
    ``by`` is "athlete" when the athlete's own action ended it."""
    key = str(previous.get("key", ""))
    kind = str(previous.get("kind", "health"))
    text = str(previous.get("text", ""))
    if key.startswith("plan_conflict:"):
        name = key.split(":", 1)[1]
        mirror = tr(MIRROR_WORDS[name]) if name in MIRROR_WORDS else name
        if by == "athlete":
            return tr(
                "VibeSynergy copies your plan to {mirror} again (confirmed by you).", mirror=mirror
            )
        return tr(
            "VibeSynergy copies your plan to {mirror} again. The other app stopped changing it.",
            mirror=mirror,
        )
    if kind == "garmin_delivery":
        return tr("Your planned workouts are on your Garmin again.")
    if kind == "login" and ":" in text:
        return tr("{source} is signed in again.", source=_head(previous))
    if kind == "silent" and ":" in text:
        return tr("{source} syncs again.", source=_head(previous))
    if kind == "token" and " expires on " in text:
        return tr("{name} no longer expires soon.", name=text.split(" expires on ", 1)[0])
    if kind in ("history", "import") and " is stuck" in text:
        return tr("{what} moves again.", what=text.split(" is stuck", 1)[0])
    return tr("Resolved: {message}", message=alert_title(previous))


def note_athlete_resolved(settings: Any, *, kind: str, key: str | None = None) -> None:
    """The athlete just resolved an alert himself (confirmed a held mirror, dismissed it,
    fixed a setting): its end is then no news, so no resolved mail or push goes out (#224).
    ``key`` names one alert; without it every open alert of ``kind`` counts."""
    store = SecretStore(settings.secrets_dir, SECRETS)
    with store.lock(STATE):
        state = store.get(STATE) or {}
        marks = dict(state.get(SELF) or {})
        marks[_identity(key) if key else f"kind:{kind}"] = utc_now().isoformat()
        store.set(STATE, {**state, SELF: marks})


def _by_athlete(key: str, previous: dict[str, Any], marks: dict[str, str]) -> bool:
    started = previous.get("since")
    for name in (_identity(key), f"kind:{previous.get('kind', 'health')}"):
        mark = marks.get(name)
        if mark and (not started or _sent_moment(mark) >= _sent_moment(str(started))):
            return True
    return False


def check(rt: Any, *, send: Any = None) -> dict[str, list[str]]:
    """Compare with what was sent before. Mail a new action, a stricter warning, or an
    operational recovery. An injury or a red day ending is not a mail. The portal's share
    (open alerts and recent events) stays in the state for the page to read. Returns the keys."""
    store = SecretStore(rt.settings.secrets_dir, SECRETS)
    with store.lock(STATE):
        result = _check_locked(rt, store, send)
    try:
        # Once a day: the AI coach's thread against what was sent (#115).
        from vibesynergy.query import coach_consistency

        coach_consistency.daily(rt)
    except Exception:  # the check is a report; it never stops the alerts
        log.warning("the continuity check failed", exc_info=True)
    try:
        # Once a week: how the AI coach's own tasks did (#61).
        from vibesynergy.query import harness_audit

        harness_audit.weekly(rt)
    except Exception:  # a report too
        log.warning("the weekly harness audit failed", exc_info=True)
    return result


def _check_locked(rt: Any, store: SecretStore, send: Any) -> dict[str, list[str]]:
    """Keep concurrent checks from claiming the same external delivery."""
    state = store.get(STATE) or {}
    deliveries = state.pop(DELIVERIES, {})
    for record in deliveries.values():
        if record["status"] == "attempting":
            record["status"] = "ambiguous"
            log.warning("Alert delivery outcome unknown: %s", record["id"])
    # Persist the classification before collecting or delivering anything else.
    if deliveries:
        store.set(STATE, {**state, DELIVERIES: deliveries})
    checked = state.pop(CHECKED, None)
    recent = state.pop(RECENT, [])
    sent_at = state.pop(SENT, {})
    episode = state.pop(EPISODE, 0)
    ended = state.pop(RESOLVED, [])
    marks = state.pop(SELF, {})
    since = datetime.fromisoformat(checked) if checked else None
    state = {k: v for k, v in state.items() if not k.startswith("job:")}  # events aren't open
    now = collect(rt, today_in(rt.settings.timezone), since)
    hold = getattr(now, "hold", frozenset())
    moment = utc_now()
    stamp = moment.isoformat()
    fresh = moment - timedelta(hours=DEDUPE_HOURS)
    marks = {
        k: v for k, v in marks.items() if _sent_moment(v) > moment - timedelta(hours=SELF_HOURS)
    }
    sent_at = {k: v for k, v in sent_at.items() if _sent_moment(v) > fresh}
    events = []
    for a in (a for a in now if a.event):
        if a.dedupe and a.dedupe in sent_at:
            continue  # the same problem was already sent in the last 24 hours
        if a.dedupe:
            sent_at[a.dedupe] = stamp
        events.append(a)
    current = {a.key: a for a in now if not a.event}
    by_identity: dict[str, str] = {}
    for key in state:
        by_identity.setdefault(_identity(key), key)
    matched = {key: by_identity[_identity(key)] for key in current if _identity(key) in by_identity}
    new = [a for key, a in current.items() if key not in matched] + events
    chosen = routes(rt.settings)
    ready = [c for c, ok in channels(rt.settings, rt.engine).items() if ok]
    open_state: dict[str, dict] = {}
    escalations: list[Alert] = []
    for key, a in current.items():
        previous = state.get(matched[key]) if key in matched else None
        if previous is None:
            episode += 1
            base = {"since": stamp, "text": a.text, "episode": episode}
        else:
            base = dict(previous)
            if _rank(a.level) > _rank(str(previous.get("level") or "warn")):
                escalations.append(a)
        open_state[key] = base | {
            "kind": a.kind,
            "level": a.level,
            "link": a.link,
            "text": a.text,
            **({"msg": a.msg} if a.msg else {}),
        }
    resolved: list[str] = []
    matched_state = set(matched.values())
    for key, previous in state.items():
        if key in matched_state:
            continue
        if _held(key, hold):
            open_state[key] = previous
            continue
        resolved.append(key)
    outgoing = [a for a in new if _pushes(a) and not _advice_repeat(a, sent_at)]
    outgoing.extend(a for a in escalations if _pushes(a) and not _advice_repeat(a, sent_at))
    escalation_keys = {a.key for a in escalations}
    finished_runs: set[str] = set()
    for alert in outgoing:
        if not alert.event:
            continue
        fill = _fill_id(alert.key)
        if fill:
            finished_runs.add(fill)
    for a in outgoing:
        if a.event:
            episode += 1
            event_id = episode
        else:
            event_id = open_state[a.key].get("episode", open_state[a.key]["since"])
        for channel in ready:
            if channel not in chosen.get(a.kind, ALL):
                continue
            if a.key in escalation_keys and not a.event:
                ident = f"{channel}:escalate:{a.key}:{event_id}:{a.level}"
            else:
                ident = f"{channel}:new:{a.key}:{event_id}"
            record = {
                "id": ident,
                "status": "pending",
                "at": stamp,
                "channel": channel,
                "phase": "new",
                "text": a.text,
                "level": a.level,
                "detail": a.detail,
                "link": a.link,
                "kind": a.kind,
            }
            if a.rich:
                record["rich"] = a.rich
            if a.entry_id is not None:
                record["entry_id"] = a.entry_id
                record["excerpt"] = a.excerpt
            if a.kind in ADVICE_KINDS and not a.event:
                record["dedupe_key"] = a.key
            deliveries[ident] = record
    tr = i18n.for_settings(rt.settings)
    for key in resolved:
        previous = {**state[key], "key": key}
        kind = previous.get("kind", "health")
        by = "athlete" if kind in QUIET_END or _by_athlete(key, previous, marks) else "self"
        ended.insert(
            0,
            {
                "key": key,
                "kind": kind,
                "level": previous.get("level", "warn"),
                "text": previous.get("text", ""),
                "since": previous.get("since"),
                "ended": stamp,
                "by": by,
            },
        )
        marks.pop(_identity(key), None)
        fill = _fill_id(key)
        if key == FULL_AI_AWAY:
            continue
        if by == "athlete" or kind in ADVICE_KINDS or (fill and fill in finished_runs):
            continue  # his own doing, ending advice, or a run that has its own finished note
        for channel in ready:
            if channel in chosen.get(kind, ALL):
                ident = f"{channel}:resolved:{key}:{previous.get('episode', previous['since'])}"
                deliveries[ident] = {
                    "id": ident,
                    "status": "pending",
                    "at": stamp,
                    "channel": channel,
                    "phase": "resolved",
                    "text": resolved_text(previous, tr, by=by),
                    "link": previous.get("link", ""),
                    "kind": kind,
                }
    week_ago = moment - timedelta(days=RESOLVED_DAYS)
    ended = [e for e in ended if _sent_moment(e["ended"]) > week_ago][:RESOLVED_KEPT]
    recent = [
        {
            "key": a.key,
            "at": stamp,
            "text": a.text,
            "level": a.level,
            "link": a.link,
            "kind": a.kind,
            "detail": a.detail,
            **_job_origin(a),
            **({"entry_id": a.entry_id, "excerpt": a.excerpt} if a.entry_id is not None else {}),
        }
        for a in events
    ] + recent
    # Commit the portal state and every channel's pending work before any external call.
    # SecretStore.set atomically replaces and fsyncs the journal; there is no open SQL
    # transaction for the watchdog's hard exit to discard.
    saved = {
        CHECKED: stamp,
        RECENT: recent[:RECENT_KEPT],
        SENT: sent_at,
        EPISODE: episode,
        RESOLVED: ended,
        SELF: marks,
        DELIVERIES: deliveries,
        **open_state,
    }
    store.set(STATE, saved)
    own_send = send is None
    send = send or (
        lambda subject, body, channel, html=None, url="/#/inbox": deliver(
            rt, subject, body, only=[channel], html=html, url=url
        )
    )
    for channel in ready:
        for phase in ("new", "resolved"):
            pending = [
                record
                for record in deliveries.values()
                if record["status"] == "pending"
                and record["channel"] == channel
                and record["phase"] == phase
            ]
            if not pending:
                continue
            for record in pending:
                record["status"] = "attempting"
            store.set(STATE, saved)
            if phase == "new":
                lines = _new_mail_lines(pending, lambda page: portal_url(rt, page))
                subject = _subject(pending)
                footer_link = _mail_footer_link(pending)
            else:
                lines = _unique([r["text"] for r in pending])
                subject = tr("VibeSynergy: resolved")
                footer_link = "#/dashboard"
            if not lines:
                for record in pending:
                    record["status"] = "delivered"
                store.set(STATE, saved)
                continue
            text = "\n\n".join(lines) + _footer(rt, footer_link)
            if channel == "email" and phase == "new":
                outcome = _send_with_html(send, subject, text, channel, rt, pending, footer_link)
            elif own_send:
                # The push opens the page it is about (#262), not always the Inbox.
                outcome = send(subject, text, channel, url=_push_url(pending))
            else:
                outcome = send(subject, text, channel)
            delivered = outcome is None or channel in outcome
            for record in pending:
                record["status"] = "delivered" if delivered else "failed"
                if delivered and record.get("dedupe_key"):
                    sent_at[record["dedupe_key"]] = f"{stamp}|{record.get('level', 'warn')}"
            store.set(STATE, saved)
    # Keep all uncertain outcomes, plus a bounded history of completed channels.
    complete = [key for key, value in deliveries.items() if value["status"] == "delivered"]
    for key in complete[:-100]:
        del deliveries[key]
    store.set(STATE, saved)
    return {
        "new": [a.key for a in new],
        "resolved": resolved,
        "open": list(open_state),
        "ambiguous": [key for key, value in deliveries.items() if value["status"] == "ambiguous"],
    }


INTERNAL = (CHECKED, RECENT, SENT, DELIVERIES, EPISODE, RESOLVED, SELF)


def _open(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"key": key, **value} for key, value in state.items() if key not in INTERNAL]


def open_alerts(settings: Any) -> list[dict[str, Any]]:
    """Every alert that is open now, whatever its route (Settings -> Alerts lists them)."""
    return _open(SecretStore(settings.secrets_dir, SECRETS).get(STATE) or {})


def _job_origin(alert: Alert) -> dict[str, str]:
    """Source and dataset of a failed sync job, from its dedupe signature."""
    if alert.kind != "job" or not alert.dedupe:
        return {}
    source, _, rest = alert.dedupe.partition("|")
    dataset = rest.partition("|")[0]
    return {"source": source, "dataset": dataset}


def _job_source(event: dict[str, Any]) -> str | None:
    if event.get("source"):
        return event["source"]
    key = str(event.get("key", ""))
    return key.split(":")[1] if key.startswith("job-source:") else None


def _recovered(event: dict[str, Any], synced: dict[tuple[str, str], datetime]) -> bool:
    """A failed sync job that a later successful sync of the same data has made moot.

    With a dataset, that dataset must have succeeded after the event; without one (older
    events), every dataset of the source must have."""
    source = _job_source(event)
    if event.get("kind") != "job" or not source or not event.get("at"):
        return False
    try:
        moment = _aware(datetime.fromisoformat(event["at"]))
    except ValueError:
        return False
    dataset = event.get("dataset")
    times = [t for (s, d), t in synced.items() if s == source and (not dataset or d == dataset)]
    return bool(times) and all(t > moment for t in times)


def _last_successes(engine: Any) -> dict[tuple[str, str], datetime]:
    from vibesynergy.store.schema import dataset_state

    with engine.connect() as conn:
        rows = conn.execute(
            select(dataset_state.c.source, dataset_state.c.dataset, dataset_state.c.last_success_at)
        ).all()
    return {(source, dataset): _aware(at) for source, dataset, at in rows if at is not None}


def for_portal(
    settings: Any, engine: Any = None, *, rt: Any = None, lang: str | None = None
) -> dict[str, list[dict[str, Any]]]:
    """What the portal shows: open alerts and recent events of the kinds routed to it.

    A failed sync job is dropped once the same data synced successfully afterwards: the
    problem is gone, so the header chip should be too. With ``rt`` an advice notice is
    made from the entry it points to when it is read (``advice_text``, #147)."""
    state = SecretStore(settings.secrets_dir, SECRETS).get(STATE) or {}
    shown = {kind for kind, channels in routes(settings).items() if "portal" in channels}
    opened = [a for a in _open(state) if a.get("kind", "health") in shown]
    recent = [
        e
        for e in state.get(RECENT, [])
        if e.get("kind") in shown
        and not (e.get("kind") == "job" and re.search(r"\bfor icloud\b", e.get("text", ""), re.I))
    ]
    if "advice" in shown:
        advice_events = SecretStore(settings.secrets_dir, SECRETS).get(ADVICE_STATE) or []
        recent = sorted([*recent, *advice_events], key=lambda e: str(e.get("at", "")), reverse=True)
    if engine is not None and any(e.get("kind") == "job" for e in recent):
        synced = _last_successes(engine)
        recent = [e for e in recent if not _recovered(e, synced)]
    tr = i18n.translator(lang) if lang else i18n.for_settings(settings)
    # A notice made from the dashboard is written in the page's language now, not the one
    # it was stored in (the server cannot know the browser's language when it is made).
    opened = [_in_language(a, tr) for a in opened]
    if rt is not None:
        recent = [advice_text(rt, e, tr) if e.get("kind") == "advice" else e for e in recent]
    recent = [
        e
        if e.get("kind") != "job" or "detail" in e
        else {
            **e,
            "text": tr(
                "Your data couldn't be updated. Check Settings → Sources or try again later."
            ),
            "detail": e.get("text", ""),
        }
        for e in recent
    ]
    week_ago = utc_now() - timedelta(days=RESOLVED_DAYS)
    resolved = [
        {
            "key": e["key"],
            "kind": e.get("kind", "health"),
            "title": alert_title(e),
            "text": resolved_text(e, tr, by=e.get("by", "self")),
            "since": e.get("since"),
            "ended": e["ended"],
            "by": e.get("by", "self"),
        }
        for e in state.get(RESOLVED, [])
        if e.get("kind", "health") in shown and _sent_moment(e["ended"]) > week_ago
    ]
    return {
        "open": opened,
        "recent": recent,
        "resolved": resolved,
        "ambiguous": [
            {"id": key, "at": record["at"], "status": record["status"]}
            for key, record in state.get(DELIVERIES, {}).items()
            if record["status"] in ("attempting", "ambiguous")
        ],
    }


def _in_language(alert: dict[str, Any], tr: Any) -> dict[str, Any]:
    msg = alert.get("msg")
    if not isinstance(msg, dict) or "key" not in msg:
        return alert
    try:
        return {**alert, "text": i18n.render(msg, tr)}
    except (KeyError, TypeError, ValueError):
        return alert


def portal_url(rt: Any, page: str = "#/dashboard") -> str:
    """The address of ``page`` on the portal, on the canonical address (#117): your own
    domain when one is set, else the tailnet name; "" when the portal has no address."""
    from vibesynergy.portal.hosts import canonical_url

    base = canonical_url(rt.settings)
    page = page if page.startswith("#/") else "#/dashboard"
    return f"{base}/{page}" if base else ""


def _send_with_html(send, subject, text, channel, rt, records, link):
    """The mail with its HTML part; a sender that takes no HTML gets plain text."""
    import inspect

    from vibesynergy import mail_html

    try:
        takes_html = "html" in inspect.signature(send).parameters
    except (TypeError, ValueError):
        takes_html = False
    if not takes_html:
        return send(subject, text, channel)
    tr = i18n.for_settings(rt.settings)
    page = mail_html.render(records, tr, title=subject, link=portal_url(rt, link))
    return send(subject, text, channel, html=page)


def _footer(rt: Any, link: str = "#/dashboard") -> str:
    portal = portal_url(rt, link)
    return f"\n\n— VibeSynergy{f' · {portal}' if portal else ''}"


# Channels ---------------------------------------------------------------------------------


def account_email(engine: Any) -> str | None:
    """The installation's account address, or None (no account, or an old schema)."""
    from vibesynergy.query import auth

    try:
        acc = auth.account(engine)
    except Exception:
        return None
    return acc["email"] if acc else None


def recipient(settings: Any, engine: Any = None) -> str | None:
    """Where alert email goes: ``[alerts] email_to``, else the account's own address (#42)."""
    if settings.alerts.get("email_to"):
        return settings.alerts["email_to"]
    return account_email(engine) if engine is not None else None


def channels(settings: Any, engine: Any = None) -> dict[str, bool]:
    """The external channels and whether each can send now. Push needs the database (a
    subscribed device), so it is only listed when ``engine`` is given."""
    out = {"email": bool(recipient(settings, engine) and mailer.configured(settings))}
    if engine is not None:
        from vibesynergy import webpush

        try:
            out["push"] = bool(webpush.subscriptions(engine))
        except Exception:  # an old schema without the table: no push
            out["push"] = False
    return out


def notify_advice(
    rt: Any,
    *,
    key: str,
    title: str,
    short: str,
    body: str,
    html: str | None = None,
    link: str = "#/dashboard",
    version: str | int | None = None,
    tag: str | None = None,
    entry_id: int | None = None,
    excerpt: str = "",
    advice_day: str | None = None,
    notice: str | None = None,
    state: str | None = None,
    quiet: bool = False,
) -> list[str]:
    """A new or changed daily advice, on the channels chosen for the kind ``advice``
    (Settings → Alerts). Push gets the short text, email the full report, the portal a
    notice at the top of the page. Returns the channels used.

    ``key`` is one per target day (#108): a new version replaces the day's notice and its
    push (``tag``). ``version`` is stored with the notice so the portal's dismissal of an
    older version does not hide the new one.

    ``entry_id`` is the stored version the notice is about (#115): the notice, the push and
    the mail link to it, and ``excerpt`` is the part of its text they show. The notice's
    text is made from that entry when it is read (``advice_text``, #147); ``notice`` is
    kept only as what it said when it was sent. ``quiet`` (a version that only reports or
    rewords) sends nothing: it points an existing notice for the day at the new version,
    so the notice never shows a replaced one, and keeps its ``version``, so a notice the
    athlete closed stays closed.

    ``advice_day`` (ISO) is the day the advice is for, the day its title names (#138); the
    continuity check holds it against the entry."""
    text = notice or clip(f"{title}: {short}", ADVICE_TEXT_LIMIT)
    chosen = routes(rt.settings).get("advice", [])
    used: list[str] = []
    store = SecretStore(rt.settings.secrets_dir, SECRETS)
    pointer = {
        "text": text,
        "link": link,
        "entry_id": entry_id,
        "excerpt": excerpt,
        "advice_day": advice_day,
        "state": state,
    }
    if quiet:
        events = store.get(ADVICE_STATE) or []
        if any(e.get("key") == key for e in events):
            store.set(
                ADVICE_STATE,
                [{**e, **pointer} if e.get("key") == key else e for e in events],
            )
        return []
    url = f"/{link}" if link.startswith("#/") else "/#/inbox"
    if "email" in chosen:
        used += deliver(rt, title, body, only=["email"], html=html)
    if "push" in chosen:
        used += deliver(rt, title, short, only=["push"], tag=tag, url=url)
    if "portal" in chosen:
        events = [e for e in store.get(ADVICE_STATE) or [] if e.get("key") != key]
        event = {
            "key": key,
            "at": utc_now().isoformat(),
            "level": "info",
            "kind": "advice",
            "detail": "",
            "version": None if version is None else str(version),
            **pointer,
        }
        store.set(ADVICE_STATE, [event, *events][:ADVICE_KEPT])
        used.append("portal")
    return used


def advice_text(rt: Any, event: dict[str, Any], tr: Any) -> dict[str, Any]:
    """An advice notice as it reads now (#147): its text, colour state and link made from
    the entry it points to (``advice_view``), never the text stored when it was sent. So a
    change of wording reaches old notices too. A notice without a stored entry keeps its
    own text (the continuity check reports it)."""
    from vibesynergy.query import advice_view

    if event.get("entry_id") is None:
        return event
    try:
        found = advice_view.for_entry_id(rt, event["entry_id"], tr)
    except Exception:
        log.debug("rendering the advice notice failed", exc_info=True)
        return event
    if found is None:
        return event
    return {
        **event,
        "text": found["notice"],
        "link": found["link"],
        "advice_day": event.get("advice_day") or found["date"],
        "state": found["state"],
        "colour": found["colour"],
        "label": found["label"],
        "stamp": found["stamp"],
    }


def deliver(
    rt: Any,
    subject: str,
    body: str,
    only: list[str] | None = None,
    html: str | None = None,
    tag: str | None = None,
    url: str = "/#/inbox",
) -> list[str]:
    """Send on every configured channel (or those in ``only``); returns the channels used.
    ``url`` is where a push opens the portal. A failure is logged, not raised."""
    settings = rt.settings
    used = []
    ready = {k: v and (only is None or k in only) for k, v in channels(settings, rt.engine).items()}
    if ready["email"]:
        try:
            extra = {"html": html} if html else {}
            mailer.send(settings, recipient(settings, rt.engine), subject, body, **extra)
            used.append("email")
        except mailer.MailError:
            log.exception("sending the alert email failed")
    if ready.get("push"):
        from vibesynergy import webpush

        try:
            extra_push = {"tag": tag} if tag else {}
            if webpush.send_all(rt, subject, body, url=url, **extra_push):
                used.append("push")
        except Exception:  # a push problem never stops the other channels
            log.exception("sending the alert push failed")
    if not used:
        log.warning("alert not sent: no alert channel configured (%s)", subject)
    return used
