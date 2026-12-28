"""Send the route of a planned session to Garmin as a private course (#988).

A route that is set at a session goes by itself (``changed`` queues a job), like the workout does;
the athlete can switch that off (``garmin_routes``) and take a route off again, and then only
their own tap sends one. The route leaves the install with the place where it starts, for the
athlete's own account and nowhere else. ``garmin_course`` remembers which courses are
ours; no other course is ever changed or deleted. A new route of the same session replaces our
course: the new one goes first, then the old one is deleted, so a failure never leaves nothing.
Garmin does not tie a course to a workout: the athlete chooses both on the watch.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any, NoReturn

from sqlalchemy import Engine, delete, insert, select, update

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.query import garmin_strength, routes
from vibesynergy.query.brouter import apart_m
from vibesynergy.query.route_suggest import made_for, outdoor_family
from vibesynergy.store.schema import garmin_course, job

log = logging.getLogger(__name__)

JOB = "garmin_course"
AUTO = "garmin_routes"  # the portal preference; absent = on
PRIVATE = 2  # Garmin's ``rulePK``: 1 is public
# In ``route_id`` of a course that Garmin did not keep private and did not delete: it is nobody's
# route any more, only something to take off.
NOT_PRIVATE = "not-private"
# In ``route_id`` of a row without a course: VibeSynergy took the course off (or never sent it)
# because of ``_why_not``, not the athlete. When that is over, the route goes again.
AWAY = "away"
# Why the route of a session in the plan does not go, as the athlete reads it on a tap.
_WHY = {
    "skipped": "this session is skipped",
    "sport": "this route was made for another sport",
}
_ACTIVITY = {"run": 1, "ride": 10}  # Garmin's activity types: running, road cycling
_FROM_DRAWING = 3  # ``sourceTypeId`` of a course made in Garmin Connect itself
_NAME_LIMIT = 40
# A course that was just made can refuse a delete for minutes. A tap waits a little; a job tries
# once and comes back later, so that it does not hold up its lane.
_WAITS_S = {True: (0, 3, 6, 12), False: (0,)}
_UNDO = timedelta(minutes=10)  # a deleted route can come back before its course goes
_GAVE_UP = timedelta(days=1)  # how long ``follow_plan`` leaves a session whose job gave up
_POINT = re.compile(r'<trkpt lon="(-?[\d.]+)" lat="(-?[\d.]+)"[^>]*>(?:\s*<ele>(-?[\d.]+)</ele>)?')


class CourseError(ValueError):
    """A sentence for the athlete."""


class NotPrivateError(CourseError):
    """Trying again would only put the route on Garmin in public once more."""


def _points(gpx: str) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    at, last = 0.0, None
    for lon, lat, height in _POINT.findall(gpx):
        here = (float(lat), float(lon))
        at += apart_m(last, here) if last else 0.0
        points.append(
            {
                "latitude": here[0],
                "longitude": here[1],
                "elevation": float(height) if height else None,
                "distance": round(at, 1),
                "timestamp": None,
            }
        )
        last = here
    if len(points) < 2:
        raise CourseError("this route has no points to send")
    return points


def _course(gpx: str, name: str, sport: str | None) -> dict[str, Any]:
    """The course as Garmin Connect's own web page saves one."""
    points = _points(gpx)
    return {
        "activityTypePk": _ACTIVITY[outdoor_family(sport) or "run"],
        "courseName": name,
        "rulePK": PRIVATE,
        "geoPoints": points,
        "startPoint": points[0],
        "coursePoints": [],
        "courseLines": [],
        "coordinateSystem": "WGS84",
        "sourceTypeId": _FROM_DRAWING,
        "elapsedSeconds": None,
        "speedMeterPerSecond": None,
        "openStreetMap": False,
        "matchedToSegments": False,
        "includeLaps": False,
        "hasPaceBand": False,
        "hasPowerGuide": False,
        "hasTurnDetectionDisabled": False,
        "favorite": False,
    }


def _name(session: dict[str, Any]) -> str:
    """The day first: many devices show only the first 15 characters."""
    day = f"{format_user_date(session['date'])[:5]} " if session["date"] else ""  # no year
    return f"{day}{session['name'] or 'Route'}"[:_NAME_LIMIT].rstrip()


def _ours(engine: Engine, session_id: str) -> list[dict[str, Any]]:
    """The courses of this session that we made, the newest first."""
    t = garmin_course
    with engine.connect() as conn:
        found = conn.execute(
            select(t)
            .where(t.c.session_id == session_id, t.c.route_id != AWAY)
            .order_by(t.c.created_at.desc())
        )
        return [dict(row) for row in found.mappings()]


def _why_not(session: dict[str, Any] | None, route: dict[str, Any] | None) -> str | None:
    """Why the route of a planned session does not go to Garmin (``_WHY``), or None."""
    if session is None or session["own"]:
        return None
    if session["status"] == "skipped":
        return "skipped"
    family = made_for(route) if route else None
    return "sport" if family and family != outdoor_family(session["sport"]) else None


def _mark_away(engine: Engine, session_id: str, away: bool, job_id: int | None = None) -> bool:
    """Set or clear the row; False when the athlete cancelled this job: then nothing is set.
    Read in the same write as the row, so that ``take_off`` (cancel, then clear) always wins."""
    ident = f"{AWAY}:{session_id}"
    row = {
        "course_id": ident,
        "subject_id": routes.SUBJECT,
        "session_id": session_id,
        "route_id": AWAY,
        "name": "",
        "queued_at": None,
        "created_at": utc_now(),
    }
    with engine.begin() as conn:
        conn.execute(delete(garmin_course).where(garmin_course.c.course_id == ident))
        status = conn.execute(select(job.c.status).where(job.c.id == job_id)).scalar()
        if away and status != "cancelled":
            conn.execute(insert(garmin_course).values(**row))
    return status != "cancelled"


def _forget(engine: Engine, course_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(delete(garmin_course).where(garmin_course.c.course_id == course_id))


def connected(rt) -> bool:
    return garmin_strength.garmin_connected(rt)


def _active(session_id: str) -> tuple[Any, ...]:
    """The session's jobs that are waiting or running."""
    return (
        job.c.dedupe_key.startswith(f"{JOB}:{session_id}:", autoescape=True),
        job.c.status.in_(("queued", "running")),
    )


def _pending(engine: Engine, session_id: str) -> bool:
    with engine.connect() as conn:
        waiting = select(job.c.id).where(*_active(session_id)).limit(1)
        return conn.execute(waiting).first() is not None


def by_itself(rt) -> bool:
    """Whether routes go to Garmin without a tap."""
    from vibesynergy.portal import prefs

    stored = prefs.read(rt.settings.data_dir)  # unreadable: nobody knows, so not by itself
    return stored is not None and stored.get(AUTO, True) is not False


def state(engine: Engine, session_id: str) -> dict[str, Any]:
    """Whether the session's route is on Garmin: ``sent`` is ``this`` (the route it has now),
    ``earlier`` (one it had before) or None; ``queued`` whether Garmin has it ready for the
    watch; ``pending`` whether it is still to be sent; ``not_private`` whether Garmin still has
    one that it did not keep private. ``why``, only when the route does not go: ``skipped``
    (the session is) or ``sport`` (the route was made for another one). No places."""
    ours = _ours(engine, session_id)
    pending = _pending(engine, session_id)
    route = routes.current(engine, session_id)
    why = _why_not(routes.holder(engine, session_id), route) if route or ours else None
    kept = {"why": why} if why else {}
    if not ours:
        return {"sent": None, "pending": pending, **kept}
    now = next((row for row in ours if route and row["route_id"] == route["id"]), None)
    row = now or ours[0]
    return {
        "sent": "this" if now else "earlier",
        "name": row["name"],
        "queued": row["queued_at"] is not None,
        "pending": pending,
        "not_private": any(row["route_id"] == NOT_PRIVATE for row in ours),
        **kept,
    }


def _body(reply: Any) -> Any:
    return reply.json() if hasattr(reply, "json") else reply


def _missing(exc: Exception) -> bool:
    from garminconnect import GarminConnectNotFoundError

    return isinstance(exc, GarminConnectNotFoundError)


def _delete(engine: Engine, api: Any, course_id: str, tap: bool) -> bool:
    """Delete one of our courses; False when Garmin keeps refusing (it stays ours)."""
    for wait in _WAITS_S[tap]:
        time.sleep(wait)
        try:
            api.delete_course(course_id)
        except Exception as exc:
            if not _missing(exc):
                log.warning("Garmin: a course was not deleted (%s)", type(exc).__name__)
                continue
        _forget(engine, course_id)
        return True
    return False


def _there(engine: Engine, api: Any, course_id: str, tap: bool) -> bool:
    """Whether the athlete still has the course on Garmin. One that is not private goes off
    again: this is read before every send, so such a course never reaches the watch."""
    try:
        course = api.get_course(course_id)
    except Exception as exc:
        if _missing(exc):
            return False
        raise
    if course.get("rulePK") == PRIVATE:
        return True
    _take_back(engine, api, course_id, tap)


def _take_back(engine: Engine, api: Any, course_id: str, tap: bool) -> NoReturn:
    """Delete a course that is not private; always raises. One that Garmin holds on to is
    remembered as such, so that ``follow_plan`` keeps trying and the athlete is told."""
    if _delete(engine, api, course_id, tap):
        raise NotPrivateError("Garmin did not keep the route private, so it was taken off again")
    with engine.begin() as conn:
        conn.execute(
            update(garmin_course)
            .where(garmin_course.c.course_id == course_id)
            .values(route_id=NOT_PRIVATE)
        )
    raise CourseError(
        "Garmin did not keep the route private and did not delete it; take it off later"
    )


def _make(
    engine: Engine, api: Any, session: dict[str, Any], route: dict[str, Any]
) -> dict[str, Any]:
    """Create the course and remember it."""
    name = _name(session)
    gpx = routes.gpx_of(engine, route["id"])
    if gpx is None:
        raise CourseError("this session has no route")
    made = _body(api.create_course(_course(gpx, name, session["sport"])))
    course_id = str(made["courseId"])
    row = {
        "course_id": course_id,
        "subject_id": routes.SUBJECT,
        "session_id": session["id"],
        "route_id": route["id"],
        "name": name,
        "queued_at": None,
        "created_at": utc_now(),
    }
    with engine.begin() as conn:
        conn.execute(insert(garmin_course).values(**row))
    return row


def _queue(engine: Engine, api: Any, row: dict[str, Any]) -> None:
    """Have Garmin send the course to the device that synced last, at its next sync."""
    course_id, device = row["course_id"], api.get_device_last_used()["userDeviceId"]
    api.client.post(
        "connectapi",
        api.garmin_connect_devicemessage_url,
        json=[
            {
                "deviceId": device,
                "messageUrl": f"course-service/course/fit/{course_id}/{device}?elevation=true",
                "messageType": "courses",
                "messageName": row["name"],
                "groupName": None,
                "priority": 1,
                "fileType": "FIT",
                "metaDataId": int(course_id),
            }
        ],
        api=True,
    )
    with engine.begin() as conn:
        conn.execute(
            update(garmin_course)
            .where(garmin_course.c.course_id == course_id)
            .values(queued_at=utc_now())
        )


def _api(rt) -> Any:
    from vibesynergy.sources.garmin.client import connect

    return connect(SecretStore(rt.settings.secrets_dir, "garmin"))


def _do(rt, work: Callable[[Any], None]) -> None:
    """One Garmin action at a time. Garmin's own error text can hold the request, and so a
    place: only the kind of error is logged, and the athlete reads a plain sentence."""
    if not connected(rt):
        raise CourseError("Garmin is not connected")
    with SecretStore(rt.settings.secrets_dir, "garmin").lock("course-write"):
        try:
            work(_api(rt))
        except CourseError:
            raise
        except Exception as exc:
            log.warning("Garmin: a course action failed (%s)", type(exc).__name__)
            raise CourseError("Garmin did not answer as expected; try again later") from None


def _cancelled(engine: Engine, job_id: int | None) -> bool:
    with engine.connect() as conn:
        status = conn.execute(select(job.c.status).where(job.c.id == job_id)).scalar()
    return status == "cancelled"


def send(rt, session_id: str, *, tap: bool = True, job_id: int | None = None) -> None:
    """Put the session's route on Garmin and have it sent to the watch; replaces our earlier
    course of this session, or one under an earlier date or name. ``tap`` False is the job: it
    leaves a course that Garmin already has ready. Raises ``CourseError`` with a
    sentence for the athlete."""
    engine = rt.engine

    def work(api: Any) -> None:
        # Asked again here: the job may have waited for the lock while the athlete switched it off.
        if _cancelled(engine, job_id) or not (tap or by_itself(rt)):
            return
        route = routes.current(engine, session_id)
        if route is None:
            raise CourseError("this session has no route")
        session = routes.holder(engine, session_id)
        if session is None:
            raise CourseError("this session is not in the plan")
        if why := _why_not(session, route):
            raise CourseError(_WHY[why])
        wanted = (route["id"], _name(session))
        ours = _ours(engine, session_id)
        for row in ours:  # first of all; a new one could end up in public just the same
            if row["route_id"] == NOT_PRIVATE:
                _take_back(engine, api, row["course_id"], tap)
        now = next((row for row in ours if (row["route_id"], row["name"]) == wanted), None)
        if now and not _there(engine, api, now["course_id"], tap):
            _forget(engine, now["course_id"])
            now = None
        if now is None:
            now = _make(engine, api, session, route)
            if not _there(engine, api, now["course_id"], tap):
                raise CourseError("Garmin did not answer as expected; try again later")
            left, held = routes.current(engine, session_id), routes.holder(engine, session_id)
            if left is None or _why_not(held, left):  # taken away or skipped in the meantime
                _later(rt, session_id, None, timedelta(0) if held else _UNDO)
                return
        if tap or now["queued_at"] is None:
            _queue(engine, api, now)
        for row in _ours(engine, session_id):
            if row["course_id"] == now["course_id"]:
                continue
            if not _delete(engine, api, row["course_id"], tap) and tap:
                _later(rt, session_id, route["id"])  # the job itself just tries again

    _do(rt, work)


def take_off(rt, session_id: str) -> None:
    """Delete our courses of this session from Garmin Connect, on the athlete's tap: what was
    still to be sent is not sent any more."""
    with rt.engine.begin() as conn:
        conn.execute(
            update(job)
            .where(*_active(session_id))
            .values(status="cancelled", finished_at=utc_now())
        )
    _mark_away(rt.engine, session_id, False)
    _off(rt, session_id, tap=True)


def _off(rt, session_id: str, *, tap: bool, keep: str | None = None) -> None:
    """Delete our courses of this session, but for the one with id ``keep``."""

    def work(api: Any) -> None:
        old = [row for row in _ours(rt.engine, session_id) if row["course_id"] != keep]
        if not all([_delete(rt.engine, api, row["course_id"], tap) for row in old]):
            raise CourseError("Garmin did not delete the route; try again later")

    _do(rt, work)


def _later(rt, session_id: str, route_id: str | None, wait: timedelta = timedelta(0)) -> None:
    # The route is in the key: a job that is already sending the earlier one does not stop this.
    rt.jobs.enqueue(
        JOB,
        {"session_id": session_id},
        priority=5,
        run_after=utc_now() + wait,
        dedupe_key=f"{JOB}:{session_id}:{route_id}",
    )


def changed(rt, session_id: str) -> None:
    """The session's route was set, changed or removed: bring Garmin in line, in a job. An own
    route (#1000) goes only on the athlete's tap; deleting one takes its course along."""
    if not connected(rt):
        return
    session = routes.holder(rt.engine, session_id)
    if session and (session["own"] or not by_itself(rt)):
        return
    route = routes.current(rt.engine, session_id)
    if route or _ours(rt.engine, session_id) or _pending(rt.engine, session_id):
        wait = timedelta(0) if session else _UNDO
        _later(rt, session_id, route["id"] if route else None, wait)


def _gave_up(engine: Engine, session_id: str) -> bool:
    """Whether a job of this session failed for good lately."""
    with engine.connect() as conn:
        dead = select(job.c.id).where(
            job.c.dedupe_key.startswith(f"{JOB}:{session_id}:", autoescape=True),
            job.c.status == "dead",
            job.c.finished_at > utc_now() - _GAVE_UP,
        )
        return conn.execute(dead.limit(1)).first() is not None


def follow_plan(rt) -> None:
    """Bring our courses in line with the plan: a session that moved or got another name gives
    its course the new date and name, one that left the plan, is skipped, got another sport or
    has no route any more has its course deleted, and a course that Garmin held on to is deleted
    after all. A session that is no longer skipped, or fits its route again, gets it back."""
    if not connected(rt):
        return
    t = garmin_course
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(t.c.session_id, t.c.name, t.c.route_id).order_by(t.c.created_at)
        ).all()
    away = [row.session_id for row in rows if row.route_id == AWAY]
    rows = [row for row in rows if row.route_id != AWAY]
    newest = {row.session_id: row.name for row in rows}
    today, auto = today_in(rt.settings.timezone), by_itself(rt)
    for session_id, course in newest.items():
        session = routes.holder(rt.engine, session_id)
        route = routes.current(rt.engine, session_id)
        renamed = False
        bare = auto and session is not None and not session["own"] and route is None
        if auto and session and session["date"] and session["date"] >= today:
            renamed = course != _name(session)
        mine = [row for row in rows if row.session_id == session_id]
        left = len(mine) > 1 or any(row.route_id == NOT_PRIVATE for row in mine)
        off = session is None or bare or _why_not(session, route) is not None
        if (off or renamed or left) and not _gave_up(rt.engine, session_id):
            _later(rt, session_id, route["id"] if route else None)
    for session_id in away:
        session = routes.holder(rt.engine, session_id)
        route = routes.current(rt.engine, session_id)
        if session is None or route is None:
            _mark_away(rt.engine, session_id, False)
        elif auto and not _why_not(session, route) and not _gave_up(rt.engine, session_id):
            _later(rt, session_id, route["id"])


def run(rt, session_id: str, job_id: int | None = None) -> None:
    """The job of ``changed`` and ``follow_plan``. An error is raised, so that the queue tries
    again later, unless the athlete took the route off in the meantime."""
    if not connected(rt):
        return
    try:
        _bring_in_line(rt, session_id, job_id)
    except NotPrivateError as exc:
        log.warning("Garmin: a course was not private and was deleted (%s)", type(exc).__name__)
    except CourseError:
        if not _cancelled(rt.engine, job_id):
            raise


def _bring_in_line(rt, session_id: str, job_id: int | None) -> None:
    session = routes.holder(rt.engine, session_id)
    route = routes.current(rt.engine, session_id)
    if session is None:
        _off(rt, session_id, tap=False)
    elif _why_not(session, route):
        # Remembered first: a course that Garmin holds on to is tried again.
        if not _mark_away(rt.engine, session_id, route is not None, job_id):
            return
        if _ours(rt.engine, session_id):
            _off(rt, session_id, tap=False)
    elif session["own"] or not by_itself(rt):  # not without a tap: only clear an earlier course
        ours = _ours(rt.engine, session_id)
        good = [row for row in ours if row["route_id"] != NOT_PRIVATE]
        now = next((row for row in good if route and row["route_id"] == route["id"]), None)
        keep = now or next(iter(good), None)
        if ours:
            _off(rt, session_id, tap=False, keep=keep["course_id"] if keep else None)
    elif route is None:
        _off(rt, session_id, tap=False)
    else:
        send(rt, session_id, tap=False, job_id=job_id)
        _mark_away(rt.engine, session_id, False)
        if len(_ours(rt.engine, session_id)) > 1:
            raise CourseError("Garmin did not delete the earlier route yet")
