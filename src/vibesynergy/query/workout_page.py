"""The workout page in the portal (#114, phase 2): texts, history and the Publish tick.

One read for the page (``page``) and the writes behind it. The texts and their history are
``workout_texts`` (phase 1); the tick is the existing guarded publication (``publication``
preview, then publish or unpublish with that preview's version) and, for new workouts,
the automatic run (``publication_auto``).

The page has two parts, kept apart all the way:

- **public**: the AI coach's public insight and the statistics block (what publishing puts
  in the description, read-only) and the athlete's own public text;
- **private**: the AI coach's comments on the workout (its assessments, read-only) and the
  athlete's own private text.

Nothing here is reachable from a share link (``portal/share.py`` lists the routes a shared
page may read, and these are not among them).

What the tick does now: publishing writes VibeSynergy's section (the insight, the statistics
and the optional weather and quote) into the description on every place under "Publish to"
(Strava and/or Garmin, #175) that has a copy of the workout, below the text that is already
there. With "Keep name, texts and gear the same everywhere" on (``text_sync``), the name, the
public text and the gear of a published workout are kept the same there as well; without it
they are not sent. The private part is never sent.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from vibesynergy import ai_view
from vibesynergy.query import annotations, publication, publication_auto, views, workout_texts
from vibesynergy.store.schema import activity_unified


def _coach_comments(rt, activity_id: str) -> list[dict[str, Any]]:
    """The AI coach's assessments of the workout, newest first: its private comments."""
    from vibesynergy.query import predictions

    try:
        entries = predictions.activity_assessments(rt.engine, activity_id)
    except ValueError:
        return []
    out = []
    for entry in entries:
        text = str(entry.get("text") or "").strip()
        if text:
            out.append({"at": entry.get("at"), "text": text})
    return out


def _stats(rt, activity_id: str, language: str) -> list[str]:
    """The statistics lines of the public section (local figures only, no provider call)."""
    try:
        block = annotations.preview(rt, activity_id, language=language)
    except (LookupError, ValueError):
        return []
    if block.get("state") != "preview":
        return []
    return [str(line) for line in block.get("stats") or [] if str(line).strip()]


def _start(rt, group: str) -> datetime | None:
    with rt.engine.connect() as conn:
        return conn.scalar(
            select(activity_unified.c.start_utc).where(activity_unified.c.group_id == group)
        )


def _destinations(rt, group: str) -> list[tuple[str, str]]:
    """The places under "Publish to" with one copy of the workout, Strava first."""
    out = []
    for destination in publication.targets(rt):
        try:
            out.append((destination, publication._source_id(rt, group, destination)))
        except publication.Conflict:
            continue
    return out


def _destination(rt, group: str) -> tuple[str | None, str | None]:
    """Where the tick publishes first (the others follow); None when no place fits."""
    found = _destinations(rt, group)
    return found[0] if found else (None, None)


def publish_state(rt, activity_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """The Publish tick of one workout.

    ``state``: ``published`` (a verified section is on the platform), ``automatic`` (not yet,
    but new workouts are public and the automatic run will publish it), ``off`` (only you),
    ``busy`` (a write or removal was interrupted: the tick retries it) or ``unavailable`` (no
    single Strava or Garmin copy to publish to). ``default`` is the setting for new workouts:
    ``public`` or ``only_me``. ``needs_review``: the places where the published section was
    changed or removed on the platform itself, so it is no longer updated there (#228);
    ``restore_section`` puts it back."""
    rt = ai_view.full(rt)  # works for the athlete on the real copies
    group = views.resolve_activity(rt.engine, activity_id)
    found = _destinations(rt, group)
    destination, source_id = found[0] if found else (None, None)
    default = "public" if publication_auto.enabled(rt) else "only_me"
    from vibesynergy.query import text_sync

    out: dict[str, Any] = {
        "destination": destination,
        # Every place the tick publishes to (#175): the first one, then the others.
        "destinations": [d for d, _ in found],
        "default": default,
        # The name and public text go to Strava and Garmin only with this sync on (phase 3).
        "texts_synced": text_sync.enabled(rt),
        "strava_private": _strava_private(rt, source_id) if destination == "strava" else False,
        "needs_review": _needs_review(rt, found),
    }
    if destination is None or source_id is None:
        return {**out, "state": "unavailable", "checked": False}
    ledger = publication._ledger(rt, destination, source_id)
    if ledger and ledger["state"] == "verified":
        return {**out, "state": "published", "checked": True}
    if ledger and ledger["state"] in ("pending", "removing"):
        return {**out, "state": "busy", "checked": ledger["state"] == "pending"}
    start = _start(rt, group)
    if start is not None and publication_auto.will_publish(
        rt, destination, source_id, start, now=now
    ):
        return {**out, "state": "automatic", "checked": True}
    return {**out, "state": "off", "checked": False}


def _needs_review(rt, found: list[tuple[str, str]]) -> list[str]:
    out = []
    for destination, source_id in found:
        ledger = publication._ledger(rt, destination, source_id)
        if ledger is None or ledger["state"] != "verified":
            continue
        if publication_auto.needs_review(rt, destination, source_id, ledger["preview_version"]):
            out.append(destination)
    return out


def _strava_private(rt, source_id: str | None) -> bool:
    """Only you can see the Strava activity (as the last sync read it). VibeSynergy cannot
    change that: Strava's API only makes an activity more private, never public."""
    from vibesynergy.store.schema import activity

    if not source_id:
        return False
    with rt.engine.connect() as conn:
        extra = conn.scalar(
            select(activity.c.extra).where(
                activity.c.source == "strava", activity.c.source_id == source_id
            )
        )
    extra = extra if isinstance(extra, dict) else {}
    return extra.get("private") is True or extra.get("visibility") == "only_me"


def _insight_versions(rt, group: str) -> list[dict[str, Any]]:
    from vibesynergy.query import publication_insight

    try:
        return publication_insight.versions(rt.engine, group)
    except (LookupError, ValueError):
        return []


def _rewrite(rt, group: str) -> dict[str, Any]:
    from vibesynergy.coach_runner import insight_rewrite

    try:
        return insight_rewrite.status(rt, group)
    except Exception:  # the page still shows the texts
        return {"state": None}


def page(rt, activity_id: str, *, language: str = "en") -> dict[str, Any]:
    """Everything the workout page shows of the texts: current texts, history, the public
    and private parts and the Publish tick."""
    group = views.resolve_activity(rt.engine, activity_id)
    found = workout_texts.texts(rt.engine, group)
    history = workout_texts.history(rt.engine, group)
    from vibesynergy.query import text_sync

    return {
        "activity_id": group,
        # Whether a saved name or public text is sent to Strava or Garmin now.
        "goes_out": text_sync.goes_out(rt, group),
        "texts": {field: found[field] for field in workout_texts.FIELDS},
        "history": [v for v in history if v["field"] in workout_texts.FIELDS],
        "public": {
            "insight": annotations.insight(rt, group),
            # Every insight the AI coach wrote, newest first (the first is the current one).
            "insight_versions": _insight_versions(rt, group),
            "rewrite": _rewrite(rt, group),
            "stats": _stats(rt, group, language),
        },
        "private": {
            "coach": _coach_comments(rt, group),
            # Your corrections of the insight: only you see them.
            "corrections": [v for v in history if v["field"] == workout_texts.CORRECTION],
        },
        "publish": publish_state(rt, group),
        "limits": {
            "name": workout_texts.MAX_NAME,
            "text": workout_texts.MAX_TEXT,
            "correction": workout_texts.MAX_CORRECTION,
        },
    }


def save_texts(
    rt,
    activity_id: str,
    *,
    name: str | None = None,
    public: str | None = None,
    private: str | None = None,
    language: str = "en",
) -> dict[str, Any]:
    """Save what the athlete changed on the page (source ``vs``, author ``portal``)."""
    done = workout_texts.set_texts(
        rt.engine, activity_id, name=name, public=public, private=private, author="portal"
    )
    return {"changed": done["changed"], **page(rt, activity_id, language=language)}


def restore_text(rt, activity_id: str, version: int, *, language: str = "en") -> dict[str, Any]:
    """Make an old version current again: a new version that copies it."""
    done = workout_texts.restore(rt.engine, version, activity_id=activity_id, author="portal")
    return {"changed": done["changed"], **page(rt, activity_id, language=language)}


class NoInsight(ValueError):
    """There is no insight to correct yet."""


def correct_insight(rt, activity_id: str, text: str, *, language: str = "en") -> dict[str, Any]:
    """Store the athlete's comment on the AI-coach insight (private) and have the AI coach
    rewrite the insight with it in mind, at once when the runner is on (``queued``)."""
    from vibesynergy.coach_runner import insight_rewrite

    group = views.resolve_activity(rt.engine, activity_id)
    if annotations.insight(rt, group).get("state") != "present":
        raise NoInsight("There is no insight from your AI coach to correct yet")
    done = workout_texts.set_correction(rt.engine, group, text, author="portal")
    queued = insight_rewrite.queue_now(rt, group) if done["changed"] else None
    return {
        "changed": done["changed"],
        "queued": queued is not None,
        **page(rt, group, language=language),
    }


class NotPublishable(publication.Conflict):
    """The tick cannot publish this workout (yet); ``code`` says why, for the page."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def set_published(
    rt, activity_id: str, on: bool, *, language: str | None = None, client=None
) -> dict[str, Any]:
    """Tick or untick Publish: the same guarded path as the publish and unpublish tools
    (preview, then write with that preview's version, read back, ledger).

    Unticking also tells the automatic run to leave the workout alone, so a workout made
    "only me" stays that way. The text is in the language set for publication (as the
    automatic run writes it), not the language the page happens to be in."""
    language = language or publication_auto.language(rt)
    group = views.resolve_activity(rt.engine, activity_id)
    destination, source_id = _destination(rt, group)
    if destination is None or source_id is None:
        raise NotPublishable(
            "no_destination", "Connect a matching Garmin or Strava activity before publishing"
        )
    result: dict[str, Any] = {"state": "unchanged", "destination": destination}
    if on:
        item = publication.preview(rt, group, destination, language=language, client=client)
        if item["state"] == "blocked":
            raise NotPublishable("no_figures", "This activity has no figures to publish yet")
        if item["state"] == "undo_pending":
            # An interrupted removal: finish it first, then publish afresh.
            publication.unpublish(
                rt, group, destination, item["preview_version"], language=language, client=client
            )
            item = publication.preview(rt, group, destination, language=language, client=client)
        if item["state"] == "ready" and not item["already_published"]:
            result = publication.publish(
                rt, group, destination, item["preview_version"], language=language, client=client
            )
        elif item["state"] == "ready":
            publication_auto.allow(rt, publication.sources(rt, group))
            result = {
                "state": "verified",
                "destination": destination,
                "others": publication.publish_others(rt, group, destination, language=language),
            }
        if publish_state(rt, group)["state"] == "published":
            # Published from VibeSynergy: the first insight follows when there is none (#114).
            from vibesynergy.coach_runner import insight_rewrite

            insight_rewrite.after_publish(rt, group)
    else:
        publication_auto.keep_private(rt, destination, source_id, now=datetime.now(UTC))
        # Removed where it is, the others follow (also a place no longer under "Publish to").
        for platform in ("strava", "garmin"):
            try:
                found_id = publication._source_id(rt, group, platform)
            except publication.Conflict:
                continue
            if not publication._ledger(rt, platform, found_id):
                continue
            mine = client if platform == destination else None
            item = publication.preview(rt, group, platform, language=language, client=mine)
            result = publication.unpublish(
                rt, group, platform, item["preview_version"], language=language, client=mine
            )
            break
    return {"result": result, "publish": publish_state(rt, group)}


def restore_section(
    rt, activity_id: str, destination: str, *, language: str | None = None, client=None
) -> dict[str, Any]:
    """Put the VibeSynergy section back on ``destination`` below the text that is there now
    (#228), after it was removed there (an app with the old text open saved over it). The
    same guarded path as the tick; the athlete's text is never changed. A section that is
    still there but edited is not overwritten (``section_changed``)."""
    language = language or publication_auto.language(rt)
    group = views.resolve_activity(rt.engine, activity_id)
    found = dict(_destinations(rt, group))
    source_id = found.get(destination)
    if source_id is None:
        raise NotPublishable(
            "no_destination", "Connect a matching Garmin or Strava activity before publishing"
        )
    ledger = publication._ledger(rt, destination, source_id)
    # "pending": an earlier try to put it back got no answer.
    if not ledger or ledger["state"] not in ("verified", "pending"):
        raise NotPublishable("not_published", "This workout is not published there")
    try:
        item = publication.preview(
            rt, group, destination, language=language, client=client, restore=True
        )
        if item["state"] != "ready":
            raise NotPublishable("no_figures", "This activity has no figures to publish yet")
        publication_auto.reviewed(rt, destination, source_id)
        result: dict[str, Any] = {"state": "verified", "destination": destination}
        if not item["already_published"] or ledger["state"] == "pending":
            result = publication.publish(
                rt,
                group,
                destination,
                item["preview_version"],
                language=language,
                client=client,
                restore=True,
            )
    except NotPublishable:
        raise
    except publication.Conflict as exc:
        raise NotPublishable("section_changed", str(exc)) from exc
    return {"result": result, "publish": publish_state(rt, group)}
