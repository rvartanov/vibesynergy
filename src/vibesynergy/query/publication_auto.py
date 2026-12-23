"""Publish new workouts by themselves ("New workouts: public").

Until October 2026 an external coach published each new activity over MCP. When it was
retired nothing called the publication any more, so Strava descriptions stopped getting
the Garmin figures although every part of the chain still worked.

With ``[publication] auto_publish = true`` (switched on in Settings → Publishing and sync)
the scheduler looks for new activities every 5 minutes. Where it publishes first is the
first place under "Publish to" (``publication.targets``, #175): Strava when it is chosen,
else Garmin. A candidate:

- started after the switch went on (``auto_publish_since``) and within the last two days,
  and at least ``SETTLE`` ago, so Garmin's figures are in;
- with Strava chosen: has exactly one Strava copy and a Garmin copy in the unified activity
  (with several Garmin copies, such as Zwift's upload and the watch recording, the one the
  figures come from), or only one Strava copy and still no Garmin copy ``WAIT_FOR_GARMIN``
  after it ended (its block then carries whatever Strava has); with only Garmin chosen: one
  Garmin copy;
- has no finished publication there yet (published by hand, or already done). A write that
  got no answer (Strava was down; ledger state ``pending``) is not finished: it is retried.

Each candidate goes through the same guarded path as the Publish button: preview, publish
with that preview version, read-back and the ledger checkpoint, then the other place under
"Publish to". A description that already holds a VibeSynergy section or changed under a pending
write is a conflict: that activity is left for review and never retried. Other failures are
retried with growing gaps, at most ``MAX_TRIES`` times. Strava's rate limit ends the run.
Attempts are kept in the ``publication`` secret store (no description text).

On the workout page (#114) this switch is "new workouts: public" (on) or "only me" (off,
the default). Unticking Publish on a workout, or removing its section with a tool, records it
as ``only_me``: the run leaves it alone on every place (``keep_private``) until it is
published by hand again (``allow``); ``will_publish`` tells the page the tick is on.

The coach's public insight (``publication_insight``) usually arrives later, with the
evening routine or the run publishing starts (#114). Each run therefore also looks at
activities verified on Strava (by this run, the Publish tick or a publish tool) whose block
lacks the coach's current insight (or still shows a withdrawn one), in the same window or
rewritten by the AI coach within it, and publishes them again through that same path: only
the VibeSynergy block is replaced, the other place under "Publish to" follows, and each
update gets a
``publication.insight`` audit row. This runs whether or not new workouts are public.

An update, or a copy to the other place, that got no answer is finished by these same runs,
with the insight and figures of that moment.

Every place under "Publish to" is checked on its own (#228): a section that was removed or
edited on Strava is left for review there (never overwritten), and Garmin still gets the
insight. The workout page shows such a place (``needs_review``) with an action to put the
section back below the text that is there now (``workout_page.restore_section``). A
description or insight that changed between the preview and the write (``publication.Stale``,
an insight written seconds after the run read the description) is previewed again, never
left for review.

Attempts are keyed by the Strava id (as before #175) or ``garmin:<id>``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.core.errors import RateLimited
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import activity_unified, audit_log, publication_ledger

log = logging.getLogger(__name__)

JOB = "publication_auto"
LOOKBACK = timedelta(days=2)
SETTLE = timedelta(minutes=10)
WAIT_FOR_GARMIN = timedelta(minutes=30)  # as agent_events: a Garmin copy is usually in by then
RETRY = timedelta(minutes=30)
MAX_TRIES = 5
KEEP = timedelta(days=14)
STATE = "auto"
# Unticked on the workout page (#114): the automatic run leaves this activity alone.
KEPT = "only_me"
ALLOWED = "allowed"  # published by hand again after that
DONE = ("published", "needs_review", "gave_up", KEPT)


def _settings(rt) -> dict[str, Any]:
    from vibesynergy.core.config import current_publication

    return current_publication(rt.settings.config_path)


def enabled(rt) -> bool:
    return _settings(rt).get("auto_publish") is True


def since(rt) -> datetime | None:
    raw = _settings(rt).get("auto_publish_since")
    if not raw:
        return None
    value = datetime.fromisoformat(str(raw))
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def language(rt) -> str:
    """The text's language: [publication] language, else the portal language, else Dutch
    (``kb_language.resolve_language``)."""
    from vibesynergy.query import kb_language

    return kb_language.resolve_language(rt.settings, _settings(rt).get("language"))


def _store(rt) -> SecretStore:
    return SecretStore(rt.settings.secrets_dir, "publication")


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def attempts(rt) -> dict[str, dict[str, Any]]:
    return dict(_store(rt).get(STATE) or {})


def attempt_key(destination: str, source_id: str) -> str:
    """Strava attempts keep their plain id (as stored before #175); Garmin's get a prefix."""
    return str(source_id) if destination == "strava" else f"{destination}:{source_id}"


def _first(rt, group: str, refs: list[str], chosen: list[str]) -> tuple[str, str] | None:
    """Where this run publishes the workout first: Strava when chosen and there is one
    Strava copy, else Garmin when only Garmin is chosen. None: nowhere (yet)."""
    from vibesynergy.query import publication_format

    strava = publication_format.copies(rt, group, refs, "strava")
    garmin = publication_format.copies(rt, group, refs, "garmin")
    if "strava" in chosen:
        return ("strava", strava[0]) if len(strava) == 1 else None
    if "garmin" in chosen:
        return ("garmin", garmin[0]) if len(garmin) == 1 else None
    return None


def _copy(rt, group: str, refs: list[str], destination: str) -> str | None:
    """The one copy of the workout on ``destination``; None when there is not exactly one."""
    from vibesynergy.query import publication_format

    found = publication_format.copies(rt, group, refs, destination)
    return found[0] if len(found) == 1 else None


def candidates(rt, *, now: datetime | None = None) -> list[dict[str, Any]]:
    from vibesynergy.query import publication, publication_format, source_removed

    if not enabled(rt):
        return []
    now = now or datetime.now(UTC)
    start = since(rt)
    if start is None:
        return []  # switched on outside the portal: no starting point, so nothing old moves
    floor = max(start, now - LOOKBACK)
    with rt.engine.connect() as conn:
        rows = (
            conn.execute(
                select(
                    activity_unified.c.group_id,
                    activity_unified.c.sources,
                    activity_unified.c.start_utc,
                    activity_unified.c.elapsed_s,
                )
                .where(
                    activity_unified.c.start_utc >= floor,
                    activity_unified.c.start_utc <= now - SETTLE,
                )
                .order_by(activity_unified.c.start_utc)
            )
            .mappings()
            .all()
        )
        ledger = _ledger_rows(conn)
        gone = source_removed.removed(conn, [r for row in rows for r in row["sources"] or []])
    chosen = publication.targets(rt)
    tried = attempts(rt)
    out = []
    for row in rows:
        refs = [r for r in row["sources"] or [] if r not in gone]  # live copies only (#151)
        first = _first(rt, row["group_id"], refs, chosen)
        if first is None:
            continue
        destination, source_id = first
        there = ledger.get(first)
        if there is not None:
            if there.state != "pending":
                continue
            copies = _copies(rt, row["group_id"], refs, chosen)
            rows_there = [ledger[copy] for copy in copies if copy in ledger]
            if _interrupted_update(there, rows_there, tried):
                continue  # refresh_candidates finishes it
        strava = publication_format.copies(rt, row["group_id"], refs, "strava")
        garmin = publication_format.copies(rt, row["group_id"], refs, "garmin")
        if not garmin and not _no_garmin_coming(row, now):
            continue
        seen = tried.get(attempt_key(destination, source_id)) or {}
        if _finished(seen, there):
            continue
        retry_at = seen.get("retry_at")
        if retry_at and datetime.fromisoformat(retry_at) > now:
            continue
        out.append(
            {
                "group_id": row["group_id"],
                "destination": destination,
                "source_id": source_id,
                "strava_id": strava[0] if len(strava) == 1 else None,
                "garmin_id": garmin[0] if garmin else None,
            }
        )
    return out


def _no_garmin_coming(row, now: datetime) -> bool:
    """A Strava-only activity is published once its Garmin copy would long be in."""
    ended = _aware(row["start_utc"]) + timedelta(seconds=float(row["elapsed_s"] or 0))
    return ended + WAIT_FOR_GARMIN <= now


def _has_insight_line(owned: str) -> bool:
    from vibesynergy.query import publication_format

    return any(
        line.startswith(f"-{labels['insight']}:")
        for line in owned.splitlines()
        for labels in publication_format.LABELS.values()
    )


def _ledger_rows(conn) -> dict[tuple[str, str], Any]:
    return {(row.source, row.source_id): row for row in conn.execute(select(publication_ledger))}


def _copies(rt, group: str, refs: list[str], chosen: list[str]) -> list[tuple[str, str]]:
    """The workout's one copy on each chosen place that has exactly one."""
    return [(d, s) for d in chosen if (s := _copy(rt, group, refs, d)) is not None]


def _private(tried: dict, ledger: dict, copies: list[tuple[str, str]]) -> bool:
    """Only me, on any place, and not published since (a workout ticked again before
    ``allow`` existed still has the old record)."""
    marks = [tried.get(attempt_key(*copy)) or {} for copy in copies]
    kept = [datetime.fromisoformat(seen["at"]) for seen in marks if seen.get("state") == KEPT]
    if not kept:
        return False
    since_then = [
        ledger[copy]
        for copy in copies
        if copy in ledger
        and ledger[copy].state == "verified"
        and _aware(ledger[copy].updated_at) > max(kept)
    ]
    return not since_then


def is_private(rt, sources: list[tuple[str, str]]) -> bool:
    with rt.engine.connect() as conn:
        ledger = _ledger_rows(conn)
    return _private(attempts(rt), ledger, sources)


def _finished(seen: dict[str, Any], there) -> bool:
    """No more attempts. "published" cannot be about a write that is still open."""
    state = seen.get("state")
    if state == "published" and there is not None and there.state == "pending":
        return False
    return state in DONE


def _interrupted_update(row, rows_there: list, tried: dict) -> bool:
    """A write without an answer on a workout that is published already: the section was on
    this copy before (or was being put back, ``reviewed``), or it is on another place. A first
    publication that was interrupted belongs to ``candidates`` (or to the athlete).
    """
    from vibesynergy.query import publication_format

    restoring = (tried.get(f"insight:{attempt_key(row.source, row.source_id)}") or {}).get(
        "restoring"
    )
    return (
        bool(restoring)
        or bool(publication_format.find_blocks(row.base_description or ""))
        or any(other.state == "verified" for other in rows_there)
    )


def _write_open(rt, candidate: dict) -> bool:
    """The ledger still waits for the outcome of a write, also when the text is there."""
    from vibesynergy.query import publication

    row = publication._ledger(rt, candidate["destination"], candidate["source_id"])
    return bool(row and row["state"] == "pending")


def refresh_candidates(rt, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Published copies whose block lacks the coach's current insight or whose update was
    interrupted (``_interrupted_update``).

    Every copy with a verified VibeSynergy section on a place under "Publish to" (each on its
    own, #228: Strava left for review does not keep Garmin waiting), however it was published
    (the automatic run, the Publish tick, a publish tool), that started within ``LOOKBACK``
    or whose insight the AI coach wrote within ``LOOKBACK`` (a rewrite after a text change
    or a correction, #114). The insight usually arrives with the evening routine or a run the
    Publish tick started, after the activity was published; a withdrawn insight removes the
    line again.
    """
    from vibesynergy.query import publication, publication_insight, source_removed

    now = now or datetime.now(UTC)
    floor = now - LOOKBACK
    rewritten = publication_insight.written_since(rt.engine, floor)
    with rt.engine.connect() as conn:
        rows = (
            conn.execute(
                select(activity_unified.c.group_id, activity_unified.c.sources)
                .where(
                    (activity_unified.c.start_utc >= floor)
                    | activity_unified.c.group_id.in_(sorted(rewritten))
                )
                .order_by(activity_unified.c.start_utc)
            )
            .mappings()
            .all()
        )
        ledger = _ledger_rows(conn)
        gone = source_removed.removed(conn, [r for row in rows for r in row["sources"] or []])
    chosen = publication.targets(rt)
    tried = attempts(rt)
    out = []
    for row in rows:
        refs = [r for r in row["sources"] or [] if r not in gone]
        copies = _copies(rt, row["group_id"], refs, chosen)
        if _private(tried, ledger, copies):
            continue  # only me: no place is touched, also not by way of another one
        rows_there = [ledger[copy] for copy in copies if copy in ledger]
        found = None
        first = True  # the first place of this workout also brings the others along
        for destination, source_id in copies:
            there = ledger.get((destination, source_id))
            if there is None or there.state not in ("verified", "pending"):
                continue
            interrupted = there.state == "pending"
            if interrupted and not _interrupted_update(there, rows_there, tried):
                continue
            owned = there.owned_block or ""
            if found is None:
                found = publication_insight.for_activity(rt.engine, row["group_id"]) or {}
            insight = publication_insight.for_place(found, publication_insight.standing(there))
            if not interrupted:
                if insight and insight["text"] in owned:
                    continue
                if not insight and not _has_insight_line(owned):
                    continue
            entry = insight["entry_id"] if insight else None
            key = attempt_key(destination, source_id)
            seen = tried.get(f"insight:{key}") or {}
            if seen.get("entry") == entry:
                if _finished(seen, there):
                    continue
                retry_at = seen.get("retry_at")
                if retry_at and datetime.fromisoformat(retry_at) > now:
                    continue
            out.append(
                {
                    "group_id": row["group_id"],
                    "destination": destination,
                    "source_id": source_id,
                    "strava_id": source_id if destination == "strava" else None,
                    "entry_id": entry,
                    "others": first,
                }
            )
            first = False
    return out


def due(rt, *, now: datetime | None = None) -> bool:
    """Asked on every scheduler tick: a failure here must not stop the other syncs."""
    try:
        return bool(candidates(rt, now=now)) or bool(refresh_candidates(rt, now=now))
    except Exception:
        log.exception("checking for activities to publish failed")
        return False


def _record(rt, key: str, now: datetime, **values: Any) -> None:
    store = _store(rt)
    with store.lock("auto"):
        state = dict(store.get(STATE) or {})
        cutoff = now - KEEP
        state = {
            key: entry
            for key, entry in state.items()
            if _aware(datetime.fromisoformat(entry.get("at") or now.isoformat())) >= cutoff
        }
        previous = state.get(key) or {}
        if previous.get("state") == KEPT and values.get("state") not in (KEPT, ALLOWED):
            return  # unticked while a run was busy: its outcome never undoes that
        state[key] = {**previous, **values, "at": now.isoformat()}
        store.set(STATE, state)


def _audit(rt, outcome: str, candidate: dict, detail: dict, action="publication.auto") -> None:
    with rt.engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="vibesynergy",
                action=action,
                target=f"{candidate['destination']}:{candidate['source_id']}",
                outcome=outcome,
                detail={"group_id": candidate["group_id"], **detail},
            )
        )


def run(rt, *, now: datetime | None = None, client=None) -> dict[str, Any]:
    """The scheduled job: publish each due candidate once, oldest first; then put a later
    coach insight into blocks already published (``_refresh_insights``)."""
    now = now or datetime.now(UTC)
    summary: dict[str, Any] = {"published": 0, "waiting": 0, "review": 0, "failed": 0}
    summary["rate_limited"] = False
    summary["insight_updated"] = 0
    found = candidates(rt, now=now)
    lang = language(rt)
    if found:
        _publish_new(rt, found, summary, lang, now, client)
    if not summary["rate_limited"]:
        _refresh_insights(rt, summary, lang, now, client)
    return summary


def _refresh_insights(rt, summary: dict, lang: str, now: datetime, client) -> None:
    """Put the coach's later insight into blocks already published, via the guarded path.

    Only the VibeSynergy block changes (publication._compose checks it is still exactly the
    verified one, else the activity is left for review); the athlete's text stays.
    """
    from vibesynergy.query import publication

    for candidate in refresh_candidates(rt, now=now):
        destination = candidate["destination"]
        key = f"insight:{attempt_key(destination, candidate['source_id'])}"
        seen = attempts(rt).get(key) or {}
        same = seen.get("entry") == candidate["entry_id"]
        tries = (int(seen.get("tries", 0)) if same else 0) + 1
        detail = {"entry_id": candidate["entry_id"], "language": lang}
        try:
            mine = client if destination == "strava" else None
            item = publication.preview(
                rt, candidate["group_id"], destination, language=lang, client=mine
            )
            if item["state"] != "ready":
                raise publication.Conflict("Garmin statistics are required before publication")
            if item["already_published"] and not candidate.get("others", True):
                # Brought along by this workout's first place earlier in this run.
                _record(rt, key, now, entry=candidate["entry_id"], state="published", tries=tries)
                continue
            if not item["already_published"] or _write_open(rt, candidate):
                result = _publish_fresh(
                    rt, candidate, item, lang, mine, others=candidate.get("others", True)
                )
                detail["others"] = _others(result)
        except RateLimited as exc:
            retry = getattr(exc, "retry_at", None)
            later = retry if isinstance(retry, datetime) and retry > now else now + RETRY
            _record(
                rt,
                key,
                now,
                entry=candidate["entry_id"],
                state="waiting",
                tries=tries - 1,
                retry_at=later.isoformat(),
            )
            summary["rate_limited"] = True
            return
        except Exception as exc:
            message = (
                str(exc)
                if isinstance(exc, publication.Conflict)
                else f"{type(exc).__name__}: {exc}"
            )[:300]
            review = _needs_review(exc)
            state = "needs_review" if review else "gave_up" if tries >= MAX_TRIES else "failed"
            ledger = publication._ledger(rt, destination, candidate["source_id"]) or {}
            _record(
                rt,
                key,
                now,
                entry=candidate["entry_id"],
                state=state,
                tries=tries,
                error=message,
                retry_at=(now + RETRY * tries).isoformat(),
                # The verified section it was about: a later publication there clears it.
                ledger=ledger.get("preview_version"),
            )
            if review:
                _audit(
                    rt,
                    "needs_review",
                    candidate,
                    {**detail, "error": message},
                    action="publication.insight",
                )
            summary["review" if review else "failed"] += 1
            log.warning(
                "insight update of %s on %s: %s", candidate["group_id"], destination, message
            )
            continue
        _record(
            rt, key, now, entry=candidate["entry_id"], state="published", tries=tries, error=None
        )
        _audit(rt, "ok", candidate, detail, action="publication.insight")
        summary["insight_updated"] += 1


def _needs_review(exc: Exception) -> bool:
    """A conflict that asks for review never fixes itself; a stale preview (``Stale``) and
    other failures may on a retry."""
    from vibesynergy.query import publication

    return (
        isinstance(exc, publication.Conflict)
        and not isinstance(exc, publication.Stale)
        and "review" in str(exc).lower()
    )


def _publish_fresh(rt, candidate: dict, item: dict, lang: str, client, *, others=True) -> dict:
    """Publish with the preview's version. When the description or the insight changed in
    between (``Stale``: the coach wrote the insight seconds after the preview, #228), preview
    once more and publish that; a second change in a row is retried by a later run."""
    from vibesynergy.query import publication

    group, destination = candidate["group_id"], candidate["destination"]
    try:
        return publication.publish(
            rt,
            group,
            destination,
            item["preview_version"],
            language=lang,
            client=client,
            others=others,
            automatic=True,
        )
    except publication.Stale:
        item = publication.preview(rt, group, destination, language=lang, client=client)
        if item["state"] != "ready":
            raise
        return publication.publish(
            rt,
            group,
            destination,
            item["preview_version"],
            language=lang,
            client=client,
            others=others,
            automatic=True,
        )


def needs_review(rt, destination: str, source_id: str, ledger_version: str | None) -> bool:
    """The automatic run left this published copy for review (#228): its section changed on
    the platform, so a new insight is no longer put there. Only while the verified section
    is still the one it was about (``ledger_version``, the ledger's ``preview_version``);
    any later publication there clears it."""
    seen = attempts(rt).get(f"insight:{attempt_key(destination, source_id)}") or {}
    return seen.get("state") == "needs_review" and seen.get("ledger") == ledger_version


def reviewed(rt, destination: str, source_id: str, *, now: datetime | None = None) -> None:
    """The athlete put the section back: no longer left for review; a later insight follows
    again."""
    key = f"insight:{attempt_key(destination, source_id)}"
    if (attempts(rt).get(key) or {}).get("state") == "needs_review":
        _record(
            rt, key, now or datetime.now(UTC), state="restored", error=None, tries=0, restoring=True
        )


def _publish_new(rt, found: list, summary: dict, lang: str, now: datetime, client) -> None:
    from vibesynergy.query import publication

    for candidate in found:
        destination = candidate["destination"]
        key = attempt_key(destination, candidate["source_id"])
        mine = client if destination == "strava" else None
        tries = int((attempts(rt).get(key) or {}).get("tries", 0)) + 1
        try:
            item = publication.preview(
                rt, candidate["group_id"], destination, language=lang, client=mine
            )
            if item["state"] != "ready":
                # No Garmin figures yet. Try again later; give up after MAX_TRIES.
                state = "gave_up" if tries >= MAX_TRIES else "waiting"
                _record(
                    rt,
                    key,
                    now,
                    state=state,
                    tries=tries,
                    retry_at=(now + RETRY * tries).isoformat(),
                )
                summary["waiting"] += 1
                continue
            if item["already_published"] and not _write_open(rt, candidate):
                _record(rt, key, now, state="published", tries=tries)
                continue
            result = _publish_fresh(rt, candidate, item, lang, mine)
        except RateLimited as exc:
            retry = getattr(exc, "retry_at", None)
            later = retry if isinstance(retry, datetime) and retry > now else now + RETRY
            _record(rt, key, now, state="waiting", tries=tries - 1, retry_at=later.isoformat())
            summary["rate_limited"] = True
            break
        except publication.Conflict as exc:
            message = str(exc)[:300]
            # Conflicts that ask for review never fix themselves; the rest may on a retry.
            review = _needs_review(exc)
            state = "needs_review" if review else "gave_up" if tries >= MAX_TRIES else "failed"
            _record(
                rt,
                key,
                now,
                state=state,
                tries=tries,
                error=message,
                retry_at=(now + RETRY * tries).isoformat(),
            )
            if review:
                _audit(rt, "needs_review", candidate, {"error": message})
            summary["review" if review else "failed"] += 1
            log.warning(
                "automatic publication of %s on %s: %s", candidate["group_id"], destination, message
            )
            continue
        except Exception as exc:  # network or provider trouble: try again later
            message = f"{type(exc).__name__}: {exc}"[:300]
            state = "gave_up" if tries >= MAX_TRIES else "failed"
            _record(
                rt,
                key,
                now,
                state=state,
                tries=tries,
                error=message,
                retry_at=(now + RETRY * tries).isoformat(),
            )
            summary["failed"] += 1
            log.warning(
                "automatic publication of %s on %s failed: %s",
                candidate["group_id"],
                destination,
                message,
            )
            continue
        others = _others(result)
        _record(rt, key, now, state="published", tries=tries, others=others, error=None)
        _audit(rt, "ok", candidate, {"language": lang, "others": others})
        summary["published"] += 1
        # "New workouts: public" is the tick on by itself: the first insight follows (#114).
        from vibesynergy.coach_runner import insight_rewrite

        insight_rewrite.after_publish(rt, candidate["group_id"])


def _others(result: dict) -> dict[str, str]:
    """Per other place under "Publish to": how it went (``publication._publish_others``)."""
    return {k: v.get("state") for k, v in (result.get("others") or {}).items()}


def will_publish(
    rt, destination: str, source_id: str, start_utc: datetime, *, now: datetime | None = None
) -> bool:
    """Whether the automatic run is still going to publish this copy: switched on (new
    workouts public), started in its window and not done, left for review or unticked.
    """
    if not enabled(rt):
        return False
    start = since(rt)
    if start is None:
        return False
    now = now or datetime.now(UTC)
    if _aware(start_utc) < max(start, now - LOOKBACK):
        return False
    key = attempt_key(destination, source_id)
    return (attempts(rt).get(key) or {}).get("state") not in DONE


def keep_private(rt, destination: str, source_id: str, *, now: datetime | None = None) -> None:
    """The athlete unticked Publish (#114): the automatic run never publishes it again."""
    _record(rt, attempt_key(destination, source_id), now or datetime.now(UTC), state=KEPT)


def keep_group_private(rt, sources: list[tuple[str, str]]) -> None:
    """The section was removed by hand: no automatic run puts it back on any place."""
    for destination, source_id in sources:
        keep_private(rt, destination, source_id)


def allow(rt, sources: list[tuple[str, str]]) -> None:
    """Published by hand (again): the automatic run may follow this workout once more."""
    tried = attempts(rt)
    for destination, source_id in sources:
        key = attempt_key(destination, source_id)
        if (tried.get(key) or {}).get("state") == KEPT:
            _record(rt, key, datetime.now(UTC), state=ALLOWED, tries=0, retry_at=None, error=None)


def status(rt) -> dict[str, Any]:
    """For Settings: switched on, since when, and the last automatic attempts."""
    tried = attempts(rt)
    recent = sorted(tried.values(), key=lambda entry: entry.get("at") or "", reverse=True)
    last_ok = next((entry["at"] for entry in recent if entry.get("state") == "published"), None)
    review = sum(1 for entry in tried.values() if entry.get("state") in ("needs_review", "gave_up"))
    problem = next(
        (
            entry.get("error")
            for entry in recent
            if entry.get("state") in ("needs_review", "gave_up", "failed") and entry.get("error")
        ),
        None,
    )
    start = since(rt)
    return {
        "enabled": enabled(rt),
        "since": start.isoformat() if start else None,
        "language": language(rt),
        "last_published_at": last_ok,
        "needs_review": review,
        "problem": problem,
    }
