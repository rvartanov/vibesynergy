"""VibeSynergy's races and events, copied one way to intervals.icu (#91).

intervals.icu only mirrors them, so it can pass them on to other services: a race as a
``RACE_A/B/C`` event (a race without a priority, and every other event, as a ``NOTE``).
The copy carries the external id ``vs-race:<id>``; the mirror only changes or removes the
copies it made itself. A race linked to an intervals.icu event it did not make (moved in by
migration 0053 or matched by the dedupe) gets no second copy, and that event is left as it
is. A change made in intervals.icu to one of its own copies is put back at the next run and
never read into VibeSynergy. Garmin is never written.

A difference only counts as another app's change when the copy changed after VibeSynergy's
last write (its ``updated`` version is newer than the one stored in ``plan_link``, #427). A
copy still as VibeSynergy wrote it that differs anyway is intervals.icu's own reading of it:
it is left as it is, logged, and never counted as a put-back. A ``NOTE`` carries no sport:
intervals.icu does not keep ``type`` on a note, so it is neither sent nor compared.

Only races and events that are not over yet are copied; past ones stay as they are. It runs
with the plan mirror (``plan_model.run_mirror``): after a sync and soon after every write.
A repeating event (#424) is copied as one ``NOTE`` per date for the next
``race_series.MIRROR_DAYS`` only (``race_series.mirror_rows``), so an open-ended series never
writes without end; the copy of a date that is skipped or no longer in it is removed.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, delete, insert, select, update

from vibesynergy.core import localisation
from vibesynergy.core.timeutil import user_today, utc_now
from vibesynergy.core.user_datetime import format_user_clock
from vibesynergy.i18n import ENGLISH, Translator
from vibesynergy.query import item_sports
from vibesynergy.store.schema import calendar_item, icu_event, plan_link

log = logging.getLogger(__name__)

PREFIX = "vs-race:"
TARGET = "intervals"
AUTHOR = "VibeSynergy"  # the plan mirror's name for its copies (plan_model.MIRROR_AUTHOR)
_ICU_SPORT = {"run": "Run", "trail": "Run", "ride": "Ride", "swim": "Swim"}


def external_id(race_id: str) -> str:
    return f"{PREFIX}{race_id}"


def _link_key(race_id: str) -> str:
    return f"race:{race_id}"


def _distance(metres: float) -> str:
    if loc := localisation.configured():
        return localisation.distance(metres, loc, digits=2)
    value = round(metres / 1000, 3)
    return f"{value:g} km"


def description(r: dict[str, Any], tr: Translator = ENGLISH) -> str:
    """The copy's text: the facts VibeSynergy holds, one per line, then the notes."""
    lines = []
    if r.get("distance_m"):
        lines.append(tr("Distance: {value}", value=_distance(float(r["distance_m"]))))
    if r.get("start_time"):
        lines.append(tr("Start: {time}", time=format_user_clock(str(r["start_time"]))))
    if r.get("goal_time"):
        lines.append(tr("Goal time: {time}", time=r["goal_time"]))
    if r.get("location"):
        lines.append(tr("Location: {place}", place=r["location"]))
    if r.get("url"):
        lines.append(str(r["url"]))
    if r.get("notes"):
        lines.append(("\n" if lines else "") + str(r["notes"]))
    return "\n".join(lines).strip()


def desired(r: dict[str, Any], tr: Translator = ENGLISH) -> dict[str, Any]:
    """The intervals.icu event a race or event should have."""
    is_race = (r.get("kind") or "race") == "race"
    letter = r.get("priority") if is_race else None
    category = f"RACE_{letter}" if letter in ("A", "B", "C") else "NOTE"
    out: dict[str, Any] = {
        "category": category,
        "name": r["name"],
        "date": r["date"],
        "end": (r["end_date"] + timedelta(days=1)) if r.get("end_date") else None,
        # intervals.icu reads a NOTE back without its type (#427): only a race carries one.
        "type": _ICU_SPORT.get(item_sports.plan_family(r) or "") if category != "NOTE" else None,
        "description": description(r, tr),
    }
    return out


def fingerprint(want: dict[str, Any]) -> str:
    body = json.dumps(want, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def _cached_shape(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("raw") or {}
    end = date.fromisoformat(str(raw["end_date_local"])[:10]) if raw.get("end_date_local") else None
    start = row.get("date")
    if isinstance(start, str):
        start = date.fromisoformat(start[:10])
    if end is not None and start is not None and end == start + timedelta(days=1):
        # intervals.icu reads a one-day event back with the next day as its end: that is the
        # copy as written (no end date), not another app's change.
        end = None
    return {
        "category": row.get("category"),
        "name": row.get("name"),
        "date": row.get("date"),
        "end": end,
        "type": row.get("type") or None,
        "description": (row.get("description") or "").strip(),
    }


def _changes(want: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "category": want["category"],
        "name": want["name"],
        "description": want["description"],
        "start_date_local": f"{want['date'].isoformat()}T00:00:00",
    }
    if want["type"]:
        out["type"] = want["type"]
    if want["end"]:
        out["end_date_local"] = f"{want['end'].isoformat()}T00:00:00"
    return out


def mirror(
    engine: Engine,
    client: Any,
    *,
    today: date | None = None,
    dry_run: bool = False,
    tr: Translator = ENGLISH,
    run: str | None = None,
    rules: Any = None,
) -> dict[str, Any]:
    """Copy every upcoming race and event whose intervals.icu copy differs; remove the copy
    of one that was deleted. One failure never stops the others.

    A copy another app changed is put back and noted in ``plan_conflict`` (#110), with the
    plan's sessions under the same mirror; while it is held, it is left as it is."""
    from vibesynergy.query import icu_plan, plan_conflict, race_series
    from vibesynergy.query.icu_plan import version_token, versions_match

    today = today or user_today()
    run = run or utc_now().isoformat(timespec="microseconds")
    out: dict[str, Any] = {
        "created": [],
        "updated": [],
        "removed": [],
        "unchanged": 0,
        "not_ours": [],
        "errors": [],
        "put_back": [],
        "held": [],
        "own_mismatch": [],
    }
    stopped = not dry_run and plan_conflict.held(engine, plan_conflict.INTERVALS)
    put_back: list[dict[str, Any]] = []
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(select(calendar_item)).mappings()]
        links = {
            r.session_id: r
            for r in conn.execute(
                select(plan_link).where(
                    plan_link.c.target == TARGET, plan_link.c.session_id.like("race:%")
                )
            )
        }
        cached = {
            r["id"]: dict(r)
            for r in conn.execute(
                select(icu_event).where(icu_event.c.external_id.like(f"{PREFIX}%"))
            ).mappings()
        }
        foreign = {
            str((r["links"] or {}).get("intervals"))
            for r in rows
            if (r["links"] or {}).get("intervals")
        }
        foreign_rows = {
            r["id"]: dict(r)
            for r in conn.execute(
                select(icu_event).where(icu_event.c.id.in_(foreign or {""}))
            ).mappings()
        }
    by_external = {r["external_id"]: r for r in cached.values()}
    copied = {k.removeprefix("race:") for k in links} | {
        str(r["external_id"]).removeprefix(PREFIX) for r in cached.values()
    }
    rows = race_series.mirror_rows(rows, copied, today)
    for r in rows:
        ident = r["id"]
        last = r.get("end_date") or r["date"]
        if last < today:
            continue  # over: its copy stays as it was
        link = links.get(_link_key(ident))
        copy = by_external.get(external_id(ident))
        if copy is None and link is not None and link.remote_id in cached:
            copy = cached[link.remote_id]
        linked = str((r["links"] or {}).get("intervals") or "")
        if copy is None and linked and linked in foreign_rows and linked not in cached:
            # The athlete's own intervals.icu event (migration or dedupe): no second copy,
            # and never changed or removed by VibeSynergy.
            out["not_ours"].append(ident)
            continue
        try:
            if r["deleted_at"] is not None:
                if copy is None:
                    if link is not None:
                        forget(engine, ident)
                    continue
                if not dry_run:
                    icu_plan.delete_event(
                        engine,
                        client,
                        reason=f"race mirror: {r['name']} deleted",
                        expected_version=version_token(copy["updated"], copy["raw"] or {}),
                        event_id=copy["id"],
                        author=AUTHOR,
                        mirror_run=run,
                    )
                    forget(engine, ident)
                out["removed"].append(ident)
                continue
            want = desired(r, tr)
            fp = fingerprint(want)
            version = version_token(copy["updated"], copy["raw"] or {}) if copy else None
            if copy is not None and _cached_shape(copy) == want:
                stale = link is None or link.fingerprint != fp or link.remote_version != version
                if stale and not dry_run:
                    _remember(engine, ident, copy["id"], version, fp)
                out["unchanged"] += 1
                continue
            # VibeSynergy last wrote this version of the race, yet the copy differs.
            restoring = copy is not None and link is not None and link.fingerprint == fp
            written = link.remote_version if restoring and link is not None else None
            if written and versions_match(written, version or ""):
                # Nobody changed the copy since that write: intervals.icu reads it back its own
                # way. No put-back, no alert, and no rewrite every run (#427).
                out["own_mismatch"].append(ident)
                continue
            # The copy changed after VibeSynergy's last write: another app changed it.
            if restoring and stopped:
                out["held"].append(ident)
                continue
            if dry_run:
                out["updated" if copy is not None else "created"].append(ident)
                continue
            if copy is not None:
                done = icu_plan.update_event(
                    engine,
                    client,
                    reason=f"race mirror: {r['name']}",
                    expected_version=version_token(copy["updated"], copy["raw"] or {}),
                    changes=_changes(want),
                    event_id=copy["id"],
                    author=AUTHOR,
                    mirror_run=run,
                )
                out["updated"].append(ident)
                if restoring:
                    put_back.append(
                        {
                            "item": _link_key(ident),
                            "name": r["name"],
                            "changed_at": copy.get("updated"),
                            "writer": plan_conflict.icu_writer(copy.get("raw")),
                        }
                    )
            else:
                done = icu_plan.create_event(
                    engine,
                    client,
                    reason=f"race mirror: {r['name']}",
                    category=want["category"],
                    start_date=want["date"],
                    end_date=want["end"],
                    name=want["name"],
                    sport=want["type"],
                    description=want["description"] or None,
                    external_id=external_id(ident),
                    author=AUTHOR,
                    mirror_run=run,
                )
                out["created"].append(ident)
            _remember(engine, ident, str(done["event_id"]), done.get("version"), fp)
        except Exception as exc:  # one failed race must not stop the others
            log.warning("race mirror: %s failed: %s", ident, exc)
            out["errors"].append({"race_id": ident, "error": str(exc)[:300]})
    if out["own_mismatch"]:
        log.warning(
            "race mirror: %s copies differ from VibeSynergy's version although nothing changed "
            "them since its last write; left as they are: %s",
            len(out["own_mismatch"]),
            ", ".join(out["own_mismatch"]),
        )
    out["put_back"] = [p["item"].removeprefix("race:") for p in put_back]
    if put_back:
        plan_conflict.record(engine, plan_conflict.INTERVALS, put_back, run=run, rules=rules)
    return out


def _remember(engine: Engine, race_id: str, remote_id: str, version: str | None, fp: str) -> None:
    """The copy's id and fingerprint (``plan_link``), and its id on the race's links."""
    key = _link_key(race_id)
    with engine.begin() as conn:
        conn.execute(
            delete(plan_link).where(plan_link.c.session_id == key, plan_link.c.target == TARGET)
        )
        conn.execute(
            insert(plan_link).values(
                session_id=key,
                target=TARGET,
                remote_id=remote_id,
                remote_version=version,
                fingerprint=fp,
                synced_at=utc_now(),
            )
        )
        links = (
            conn.execute(
                select(calendar_item.c.links).where(calendar_item.c.id == race_id)
            ).scalar()
            or {}
        )
        if links.get("intervals") != remote_id:
            conn.execute(
                update(calendar_item)
                .where(calendar_item.c.id == race_id)
                .values(links={**links, "intervals": remote_id})
            )


def forget(engine: Engine, race_id: str) -> None:
    key = _link_key(race_id)
    with engine.begin() as conn:
        conn.execute(
            delete(plan_link).where(plan_link.c.session_id == key, plan_link.c.target == TARGET)
        )
        links = (
            conn.execute(
                select(calendar_item.c.links).where(calendar_item.c.id == race_id)
            ).scalar()
            or {}
        )
        if "intervals" in links:
            conn.execute(
                update(calendar_item)
                .where(calendar_item.c.id == race_id)
                .values(links={k: v for k, v in links.items() if k != "intervals"})
            )
