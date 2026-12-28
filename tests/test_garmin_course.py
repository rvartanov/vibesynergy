"""Sending the route of a planned session to Garmin (#988). A fake Garmin and made-up places."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from garminconnect import GarminConnectNotFoundError
from sqlalchemy import delete, insert, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import prefs
from vibesynergy.query import garmin_course, routes
from vibesynergy.query.brouter import LoopRoute
from vibesynergy.store.schema import garmin_course as ledger
from vibesynergy.store.schema import job, plan_session

GPX = (
    '<gpx><trkpt lon="2.5" lat="1.5"><ele>4.25</ele></trkpt>'
    '<trkpt lon="2.51" lat="1.5"></trkpt><trkpt lon="2.5" lat="1.5"><ele>5</ele></trkpt></gpx>'
)


class FakeGarmin:
    garmin_connect_devicemessage_url = "/messages"

    def __init__(self) -> None:
        self.client = self
        self.courses: dict[str, dict] = {"1": {"courseName": "Their own", "rulePK": 1}}
        self.messages: list[dict] = []
        self.locked = 0  # how many deletes are refused first
        self.push_fails = False
        self.public = False

    def create_course(self, course: dict) -> dict:
        course_id = 100 + len(self.messages) + len(self.courses)
        self.courses[str(course_id)] = course | ({"rulePK": 1} if self.public else {})
        return {"courseId": course_id}

    def get_course(self, course_id: str) -> dict:
        if course_id not in self.courses:
            raise GarminConnectNotFoundError("gone")
        return self.courses[course_id]

    def delete_course(self, course_id: str) -> None:
        if self.locked:
            self.locked -= 1
            raise RuntimeError("API Error 429 for /course/404 lat 1.5")
        self.get_course(course_id)
        del self.courses[course_id]

    def get_device_last_used(self) -> dict:
        return {"userDeviceId": 77}

    def post(self, service: str, url: str, **kwargs) -> None:
        if self.push_fails:
            raise RuntimeError("API Error 500 lat 1.5")
        self.messages += kwargs["json"]

    def ours(self) -> list[str]:
        return [c["courseName"] for key, c in self.courses.items() if key != "1"]


@pytest.fixture
def garmin(runtime, monkeypatch):
    fake = FakeGarmin()
    monkeypatch.setattr(garmin_course, "_api", lambda rt: fake)
    monkeypatch.setattr(garmin_course, "connected", lambda rt: True)
    monkeypatch.setattr(garmin_course.time, "sleep", lambda s: None)
    with runtime.engine.begin() as conn:
        conn.execute(
            insert(plan_session).values(
                id="ride",
                plan_id="season",
                date=date(2026, 3, 16),
                sport="Ride",
                name="Long ride",
                workout={},
                status="planned",
                version=1,
            )
        )
    routes.add_start(runtime.engine, name="Home", latitude=1.5, longitude=2.5)
    return fake


def _new_route(rt, session_id="ride", profile="trekking") -> None:
    found = LoopRoute(
        gpx=GPX,
        distance_m=2200,
        ascent_m=5,
        surface_m={},
        signals_at_m=(),
        repeated_share=0.0,
        direction=0,
        out_and_back=True,
        radius_m=100,
        attempts=1,
        within_tolerance=True,
    )
    start = routes.starts(rt.engine)[0]["id"]
    routes.save(rt.engine, session_id, start, found, params={"profile": profile}, author="user")


def _state(rt) -> dict:
    return garmin_course.state(rt.engine, "ride")


def test_a_route_becomes_a_private_course(runtime, garmin) -> None:
    assert _state(runtime) == {"sent": None, "pending": False}
    with pytest.raises(ValueError, match="no route"):
        garmin_course.send(runtime, "ride")
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    (course,) = [c for key, c in garmin.courses.items() if key != "1"]
    assert course["courseName"] == "16-03 Long ride"
    assert course["rulePK"] == garmin_course.PRIVATE and course["activityTypePk"] == 10
    first, second, last = course["geoPoints"]
    assert (first["latitude"], first["longitude"], first["elevation"]) == (1.5, 2.5, 4.25)
    assert second["elevation"] is None and second["distance"] == pytest.approx(1111.6, abs=1)
    assert last["distance"] == pytest.approx(2223.1, abs=1)
    (message,) = garmin.messages
    assert message["messageType"] == "courses" and message["deviceId"] == 77
    assert _state(runtime) == {
        "sent": "this",
        "name": "16-03 Long ride",
        "queued": True,
        "pending": False,
        "not_private": False,
    }


def test_sending_again_makes_no_second_course(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    garmin_course.send(runtime, "ride")
    assert len(garmin.ours()) == 1 and len(garmin.messages) == 2
    # The athlete deleted it on Garmin: it is made again.
    garmin.courses = {"1": garmin.courses["1"]}
    garmin_course.send(runtime, "ride")
    assert len(garmin.ours()) == 1


def test_a_new_route_replaces_ours_and_nothing_else(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    _new_route(runtime)
    assert _state(runtime)["sent"] == "earlier"
    garmin.locked = 2  # Garmin refuses at first
    garmin_course.send(runtime, "ride")
    assert len(garmin.ours()) == 1 and _state(runtime)["sent"] == "this"
    routes.remove(runtime.engine, "ride")
    assert _state(runtime)["sent"] == "earlier"
    garmin_course.take_off(runtime, "ride")
    assert _state(runtime) == {"sent": None, "pending": False} and list(garmin.courses) == ["1"]


def test_a_course_garmin_keeps_stays_known(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    garmin.locked = 99
    with pytest.raises(ValueError, match="did not delete"):
        garmin_course.take_off(runtime, "ride")
    assert _state(runtime)["sent"] == "this"
    garmin.locked = 0
    with runtime.engine.begin() as conn:  # also after the session left the plan
        conn.execute(delete(plan_session))
    garmin_course.take_off(runtime, "ride")
    assert not garmin.ours()


def test_failures_are_told_without_a_place(runtime, garmin, caplog) -> None:
    _new_route(runtime)
    garmin.push_fails = True
    with pytest.raises(ValueError, match="try again later") as failed:
        garmin_course.send(runtime, "ride")
    assert "1.5" not in str(failed.value) and "1.5" not in caplog.text
    assert _state(runtime)["queued"] is False  # the course is there and stays ours
    garmin.push_fails = False
    garmin_course.send(runtime, "ride")
    assert len(garmin.ours()) == 1 and _state(runtime)["queued"] is True


def test_a_course_that_is_not_private_is_taken_off(runtime, garmin) -> None:
    _new_route(runtime)
    garmin.public = True
    with pytest.raises(ValueError, match="private"):
        garmin_course.send(runtime, "ride")
    assert not garmin.ours() and not garmin.messages
    with runtime.engine.connect() as conn:
        assert conn.execute(select(ledger)).first() is None


def test_nothing_happens_without_garmin(runtime, garmin, monkeypatch) -> None:
    _new_route(runtime)
    monkeypatch.setattr(garmin_course, "connected", lambda rt: False)
    with pytest.raises(ValueError, match="not connected"):
        garmin_course.send(runtime, "ride")
    assert not garmin.ours()


def _work(rt) -> list[str]:
    """Do the queued route jobs as the worker does; returns the errors."""
    errors = []
    while waiting := rt.jobs.claim("test", kinds=(garmin_course.JOB,)):
        try:
            garmin_course.run(rt, waiting.payload["session_id"], waiting.id)
            rt.jobs.complete(waiting.id)
        except ValueError as exc:
            errors.append(str(exc))
            rt.jobs.fail(waiting.id, str(exc))
    return errors


def test_a_route_goes_and_is_replaced_by_itself(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    assert _state(runtime) == {"sent": None, "pending": True}
    assert _work(runtime) == [] and _state(runtime)["sent"] == "this"
    garmin_course.run(runtime, "ride")  # already there: nothing is sent twice
    assert len(garmin.messages) == 1
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == [] and len(garmin.ours()) == 1
    routes.remove(runtime.engine, "ride")
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == [] and garmin.ours() == []


def test_a_route_chosen_while_another_is_being_sent_goes_too(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    running = runtime.jobs.claim("test", kinds=(garmin_course.JOB,))
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    assert running and _work(runtime) == []
    assert _state(runtime)["sent"] == "this" and len(garmin.ours()) == 1


def test_an_old_course_garmin_holds_on_to_goes_later(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    _new_route(runtime)
    garmin.locked = 99
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == ["Garmin did not delete the earlier route yet"]
    assert _state(runtime)["sent"] == "this" and len(garmin.ours()) == 2
    garmin.locked = 0
    with runtime.engine.begin() as conn:
        conn.execute(update(job).values(run_after=job.c.created_at))
    assert _work(runtime) == [] and len(garmin.ours()) == 1


def test_a_public_course_is_not_tried_again(runtime, garmin) -> None:
    _new_route(runtime)
    garmin.public = True
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == [] and not garmin.ours()
    assert _state(runtime) == {"sent": None, "pending": False}


def test_switched_off_or_taken_off_nothing_goes(runtime, garmin, monkeypatch) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    garmin_course.take_off(runtime, "ride")
    garmin_course.follow_plan(runtime)
    assert _state(runtime)["pending"] is False
    prefs.save(runtime.settings.data_dir, {"garmin_routes": False})
    garmin_course.changed(runtime, "ride")
    assert _state(runtime)["pending"] is False
    prefs.save(runtime.settings.data_dir, {"garmin_routes": None})
    monkeypatch.setattr(garmin_course, "connected", lambda rt: False)
    garmin_course.changed(runtime, "ride")
    assert _state(runtime)["pending"] is False


def test_a_route_without_a_workout_goes_on_a_tap_only(runtime, garmin) -> None:
    own = routes.add_own(runtime.engine, name="Sunday", sport="Run")
    _new_route(runtime, own)
    garmin_course.changed(runtime, own)
    assert garmin_course.state(runtime.engine, own) == {"sent": None, "pending": False}
    garmin_course.send(runtime, own)
    garmin_course.follow_plan(runtime)
    assert garmin.ours() == ["Sunday"] and _work(runtime) == []
    routes.change_own(runtime.engine, own, removed=True)
    garmin_course.changed(runtime, own)
    assert _work(runtime) == [] and garmin.ours() == ["Sunday"]  # there is still an undo
    with runtime.engine.begin() as conn:
        conn.execute(update(job).values(run_after=job.c.created_at))
    assert _work(runtime) == [] and garmin.ours() == []


def test_a_moved_session_gives_its_course_the_new_date(runtime, garmin, monkeypatch) -> None:
    monkeypatch.setattr(garmin_course, "today_in", lambda tz: date(2026, 3, 1))
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    garmin_course.follow_plan(runtime)
    assert _state(runtime)["pending"] is False
    with runtime.engine.begin() as conn:
        conn.execute(update(plan_session).values(date=date(2026, 3, 18)))
    garmin_course.follow_plan(runtime)
    assert _work(runtime) == [] and garmin.ours() == ["18-03 Long ride"]


def test_a_public_course_never_reaches_the_watch(runtime, garmin) -> None:
    _new_route(runtime)
    garmin.public, garmin.locked = True, 99
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == [
        "Garmin did not keep the route private and did not delete it; take it off later"
    ]
    with pytest.raises(ValueError, match="private"):
        garmin_course.send(runtime, "ride")
    assert garmin.messages == [] and len(garmin.ours()) == 1
    garmin.locked = 0
    with pytest.raises(ValueError, match="taken off again"):
        garmin_course.send(runtime, "ride")
    assert garmin.ours() == []


def test_taking_it_off_also_stops_what_was_still_to_go(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    running = runtime.jobs.claim("test", kinds=(garmin_course.JOB,))
    garmin_course.take_off(runtime, "ride")
    garmin_course.run(runtime, "ride", running.id)
    assert garmin.ours() == [] and _state(runtime) == {"sent": None, "pending": False}


def test_switched_off_after_it_was_queued_nothing_goes(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    prefs.save(runtime.settings.data_dir, {"garmin_routes": False})
    assert _work(runtime) == [] and garmin.ours() == []


def test_the_plan_clears_what_is_left(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    _new_route(runtime)
    garmin.locked = 99
    garmin_course.send(runtime, "ride")
    garmin.locked = 0
    with runtime.engine.begin() as conn:  # the job for it gave up
        conn.execute(update(job).values(status="dead", finished_at=utc_now()))
    garmin_course.follow_plan(runtime)
    assert _state(runtime)["pending"] is False  # not at once again
    with runtime.engine.begin() as conn:
        conn.execute(update(job).values(finished_at=utc_now() - timedelta(days=2)))
    garmin_course.follow_plan(runtime)
    assert _work(runtime) == [] and len(garmin.ours()) == 1
    with runtime.engine.begin() as conn:
        conn.execute(delete(plan_session))
    garmin_course.follow_plan(runtime)
    assert _work(runtime) == [] and garmin.ours() == []


def test_an_answer_that_cannot_be_read_gets_a_plain_sentence(runtime, garmin, monkeypatch) -> None:
    _new_route(runtime)

    def broken(course):
        raise ValueError("Expecting value: line 1")

    monkeypatch.setattr(garmin, "create_course", broken)
    with pytest.raises(ValueError, match="try again later"):
        garmin_course.send(runtime, "ride")


def test_taken_off_while_the_job_is_busy_it_stays_off(runtime, garmin, monkeypatch) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")

    def refuse(course_id):  # the athlete taps Take off while Garmin refuses the job's delete
        with runtime.engine.begin() as conn:
            conn.execute(
                update(job).where(*garmin_course._active("ride")).values(status="cancelled")
            )
        raise RuntimeError("API Error 429")

    monkeypatch.setattr(garmin, "delete_course", refuse)
    worker = runtime.worker(lane="webhook")
    assert worker.run_once()
    monkeypatch.undo()
    monkeypatch.setattr(garmin_course, "_api", lambda rt: garmin)
    monkeypatch.setattr(garmin_course, "connected", lambda rt: True)
    garmin_course.take_off(runtime, "ride")
    assert not worker.run_once()
    assert garmin.ours() == [] and _state(runtime) == {"sent": None, "pending": False}


def test_switched_off_the_course_of_the_route_it_has_stays(runtime, garmin) -> None:
    prefs.save(runtime.settings.data_dir, {"garmin_routes": False})
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    _new_route(runtime)
    garmin.locked = 99
    garmin_course.send(runtime, "ride")
    routes.undo(runtime.engine, "ride")  # back to the first route, whose course is the older one
    garmin_course.send(runtime, "ride")
    garmin.locked = 0
    assert _work(runtime) == [] and len(garmin.ours()) == 1
    assert _state(runtime)["sent"] == "this"


def test_preferences_that_cannot_be_read_send_nothing(runtime, garmin) -> None:
    data_dir = runtime.settings.data_dir
    prefs.save(data_dir, {"garmin_routes": False})
    prefs.path(data_dir).write_text("{")
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    garmin_course.run(runtime, "ride")
    assert not _state(runtime)["pending"] and garmin.ours() == []
    prefs.save(data_dir, {"language": "nl"})  # saving something else does not switch it on
    assert not garmin_course.by_itself(runtime)
    prefs.save(data_dir, {"garmin_routes": True})
    assert garmin_course.by_itself(runtime)


def test_switched_off_while_the_job_waits_for_its_turn(runtime, garmin, monkeypatch) -> None:
    _new_route(runtime)

    def turn(rt):  # the athlete switches it off just before the job gets the lock
        prefs.save(rt.settings.data_dir, {"garmin_routes": False})
        return garmin

    monkeypatch.setattr(garmin_course, "_api", turn)
    garmin_course.run(runtime, "ride")
    assert garmin.ours() == [] and garmin.messages == []


@pytest.mark.parametrize("tap", [True, False])
def test_a_route_removed_during_its_first_upload_goes_off(
    runtime, garmin, monkeypatch, tap
) -> None:
    _new_route(runtime)
    create = garmin.create_course

    def removed(course):
        routes.remove(runtime.engine, "ride")
        garmin_course.changed(runtime, "ride")
        return create(course)

    monkeypatch.setattr(garmin, "create_course", removed)
    if tap:
        garmin_course.send(runtime, "ride")
    else:
        garmin_course.run(runtime, "ride")
    assert garmin.messages == [] and _state(runtime)["pending"]
    assert _work(runtime) == [] and garmin.ours() == []


def test_a_course_without_a_route_is_seen_later(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    routes.remove(runtime.engine, "ride")
    garmin_course.follow_plan(runtime)
    assert _work(runtime) == [] and garmin.ours() == []


def test_the_course_holds_the_route_it_is_kept_as(runtime, garmin, monkeypatch) -> None:
    _new_route(runtime)
    first = routes.current(runtime.engine, "ride")
    holder = routes.holder

    def replaced(engine, session_id):  # another one is set after the first was read
        if routes.current(engine, session_id)["id"] == first["id"]:
            _new_route(runtime)
            with engine.begin() as conn:
                newest = routes.current(engine, session_id)["id"]
                conn.execute(
                    update(routes.route)
                    .where(routes.route.c.id == newest)
                    .values(gpx=GPX.replace('lat="1.5"', 'lat="1.6"'))
                )
        return holder(engine, session_id)

    monkeypatch.setattr(garmin_course.routes, "holder", replaced)
    garmin_course.send(runtime, "ride")
    with runtime.engine.connect() as conn:
        assert conn.execute(select(ledger.c.route_id)).scalars().all() == [first["id"]]
    (course,) = [c for key, c in garmin.courses.items() if key != "1"]
    assert course["startPoint"]["latitude"] == 1.5


@pytest.mark.parametrize("auto", [True, False])
def test_a_public_course_garmin_keeps_is_told_and_tried_again(runtime, garmin, auto) -> None:
    prefs.save(runtime.settings.data_dir, {"garmin_routes": auto})
    _new_route(runtime)
    garmin.public, garmin.locked = True, 99
    with pytest.raises(ValueError, match="did not delete it"):
        garmin_course.send(runtime, "ride")
    assert _state(runtime)["not_private"] and _state(runtime)["sent"] != "this"
    garmin_course.follow_plan(runtime)
    assert _work(runtime) and len(garmin.ours()) == 1  # and no second one in public
    garmin.locked = 0
    with runtime.engine.begin() as conn:
        conn.execute(update(job).values(run_after=job.c.created_at))
    assert _work(runtime) == [] and garmin.ours() == [] and garmin.messages == []


def _set(rt, **values) -> None:
    with rt.engine.begin() as conn:
        conn.execute(update(plan_session).values(**values))
    garmin_course.follow_plan(rt)


def test_a_skipped_session_takes_its_course_off_until_it_is_back(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == [] and len(garmin.ours()) == 1
    _set(runtime, status="skipped")
    assert _work(runtime) == [] and garmin.ours() == []
    assert _state(runtime) == {"sent": None, "pending": False, "why": "skipped"}
    with pytest.raises(ValueError, match="skipped"):
        garmin_course.send(runtime, "ride")
    garmin_course.follow_plan(runtime)
    assert _work(runtime) == [] and garmin.ours() == []
    _set(runtime, status="planned")
    assert _work(runtime) == [] and len(garmin.ours()) == 1
    assert _state(runtime)["sent"] == "this" and "why" not in _state(runtime)
    # What the athlete took off stays off, also after a skip.
    garmin_course.take_off(runtime, "ride")
    _set(runtime, status="skipped")
    _set(runtime, status="planned")
    assert _work(runtime) == [] and garmin.ours() == []


def test_a_route_for_another_sport_does_not_go(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == [] and len(garmin.ours()) == 1
    _set(runtime, sport="Run")
    assert _work(runtime) == [] and garmin.ours() == []
    assert _state(runtime)["why"] == "sport"
    with pytest.raises(ValueError, match="another sport"):
        garmin_course.send(runtime, "ride")
    _new_route(runtime, profile="hiking-mountain")
    garmin_course.changed(runtime, "ride")
    assert _work(runtime) == [] and len(garmin.ours()) == 1
    _set(runtime, sport="Ride")  # the other way round, and back
    assert _work(runtime) == [] and garmin.ours() == []
    _set(runtime, sport="Run")
    assert _work(runtime) == [] and len(garmin.ours()) == 1


def test_taken_off_while_skipped_it_stays_off(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    _set(runtime, status="skipped")
    assert _work(runtime) == [] and garmin.ours() == []
    garmin_course.take_off(runtime, "ride")
    _set(runtime, status="planned")
    assert _work(runtime) == [] and garmin.ours() == []


def test_taken_off_while_the_skip_is_being_followed_it_stays_off(runtime, garmin) -> None:
    _new_route(runtime)
    garmin_course.send(runtime, "ride")
    _set(runtime, status="skipped")
    claimed = runtime.jobs.claim("test", kinds=(garmin_course.JOB,))
    garmin_course.take_off(runtime, "ride")  # while the worker holds the job
    garmin_course.run(runtime, "ride", claimed.id)
    _set(runtime, status="planned")
    assert _work(runtime) == [] and garmin.ours() == []
