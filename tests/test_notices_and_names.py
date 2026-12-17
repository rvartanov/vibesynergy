"""Notices in the page's language, the stored activity name everywhere, demo names (#659)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from test_evidence import START, activity, put

from vibesynergy import alerts, i18n
from vibesynergy.derive import unify
from vibesynergy.query import dashboard, journal, workout_texts
from vibesynergy.sources import demo
from vibesynergy.store.schema import activity_unified


def _unified_name(rt, group="garmin:1"):
    with rt.engine.connect() as conn:
        return conn.execute(
            select(activity_unified.c.name).where(activity_unified.c.group_id == group)
        ).scalar_one()


def test_a_stored_name_wins_in_every_list_and_survives_a_rebuild(runtime):
    put(runtime, "garmin", replace(activity(), name="Easy run"))
    assert _unified_name(runtime) == "Easy run"
    workout_texts.set_texts(runtime.engine, "garmin:1", name="Herstelloop", source="vs")
    assert _unified_name(runtime) == "Herstelloop"  # at once, no wait for a sync
    unify.rebuild(runtime.engine)
    assert _unified_name(runtime) == "Herstelloop"  # and after the next rebuild
    put(runtime, "garmin", replace(activity(), name="Garmin renamed it"))
    assert _unified_name(runtime) == "Herstelloop"
    workout_texts.set_texts(runtime.engine, "garmin:1", name="Rustige duurloop", source="ai")
    assert _unified_name(runtime) == "Rustige duurloop"


def test_a_cleared_stored_name_gives_the_sources_name_back(runtime):
    put(runtime, "garmin", replace(activity(), name="Easy run"))
    workout_texts.set_texts(runtime.engine, "garmin:1", name="Herstelloop", source="vs")
    workout_texts.set_texts(runtime.engine, "garmin:1", name="", source="vs")
    with runtime.engine.connect() as conn:
        assert workout_texts.stored_name(workout_texts.latest_names(conn), ["garmin:1"]) is None
    put(runtime, "garmin", replace(activity(), name="Morning run"))
    assert _unified_name(runtime) == "Morning run"


def test_the_stored_name_reaches_the_activity_list_and_the_day(runtime):
    from vibesynergy.core.timeutil import Window
    from vibesynergy.query import views

    put(runtime, "garmin", replace(activity(), name="Easy run"))
    workout_texts.set_texts(runtime.engine, "garmin:1", name="Herstelloop")
    found = views.activities(runtime.engine, Window(START.date(), START.date()))
    assert [a["name"] for a in found["activities"]] == ["Herstelloop"]


def test_the_coach_skipped_notice_is_in_dutch_with_the_users_date_format(runtime, monkeypatch):
    from vibesynergy.query import coach_tasks

    monkeypatch.setattr(
        coach_tasks,
        "status_for",
        lambda rt, now=None: [{"title": "Morning advice", "missing": ["2026-09-24"]}],
    )
    nl = dashboard._coach_runs(runtime, runtime.engine, "Europe/Amsterdam", i18n.translator("nl"))
    assert nl[0]["message"] == "Je AI-coach heeft de ochtendadvies overgeslagen (24-09-2026)."
    en = dashboard._coach_runs(runtime, runtime.engine, "Europe/Amsterdam", i18n.ENGLISH)
    assert "(24-09-2026)" in en[0]["message"] and "2026-09-24" not in en[0]["message"]


def test_a_notice_stored_in_english_is_shown_in_the_pages_language(runtime, monkeypatch):
    today = date(2026, 9, 25)
    journal.log_injury(
        runtime.engine, today=today, body_part="achilles", side="right", pain=2, when=today
    )
    later = today + timedelta(days=10)
    injuries = journal.injuries(runtime.engine, later)
    recovery = {"hrv_low_days": 0, "hr.resting": None}
    english = dashboard._attention(runtime.engine, later, recovery, {}, injuries, [], i18n.ENGLISH)
    notice = next(n for n in english if n["area"] == "injury")
    assert "No pain logged for 10 days" in notice["message"]
    assert isinstance(notice["message"], i18n.Text)

    stored = alerts.Alert("injury:x", "warn", notice["message"], msg=notice["message"].message())
    monkeypatch.setattr(alerts, "collect", lambda rt, today, since=None: [stored])
    alerts.check(runtime, send=lambda *a: None)
    shown = alerts.for_portal(runtime.settings, runtime.engine, lang="nl")["open"]
    assert "10 dagen geen pijn vastgelegd" in shown[0]["text"]
    assert (
        "No pain logged" in alerts.for_portal(runtime.settings, runtime.engine)["open"][0]["text"]
    )


def test_a_notice_made_from_a_translated_task_name_follows_the_language() -> None:
    en = i18n.ENGLISH(
        "Your AI coach skipped the {task} ({day}).",
        task=i18n.ENGLISH("Morning advice").lower(),
        day="24-09-2026",
    )
    again = i18n.render(en.message(), i18n.translator("nl"))
    assert again == "Je AI-coach heeft de ochtendadvies overgeslagen (24-09-2026)."


def test_the_demo_names_its_sessions_in_the_regions_language() -> None:
    zone = ZoneInfo("Europe/Amsterdam")
    nl = i18n.translator("nl")
    tuesday, wednesday, saturday = date(2026, 10, 13), date(2026, 10, 14), date(2026, 10, 17)
    names_nl = {
        demo.activity_payload(d, zone, nl)["name"]
        for d in (tuesday, wednesday, saturday, date(2026, 10, 18), date(2026, 10, 15))
        if demo.activity_payload(d, zone, nl)
    }
    assert names_nl and all("run" not in n.lower() or "loop" in n.lower() for n in names_nl)
    assert demo.activity_payload(wednesday, zone)["name"] == "Easy run"
    assert demo.activity_payload(wednesday, zone, nl)["name"] == "Rustige duurloop"
    assert demo.activity_payload(tuesday, zone, nl)["name"].startswith("Intervallen ")


def test_the_demo_language_follows_the_region(runtime) -> None:
    assert demo.session_language(runtime.settings).lang == "nl"  # the default region is nl
