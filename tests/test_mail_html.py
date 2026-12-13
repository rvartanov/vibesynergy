"""The coach and alert mail as HTML."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from vibesynergy import alerts, mail_html
from vibesynergy.i18n import translator


def test_coach_mail_has_sections_chips_and_escapes() -> None:
    record = {
        "kind": "daily_coach",
        "rich": {
            "text": "Rust houden <vandaag>.",
            "sessions": [{"title": "Rustdag", "decision": "keep", "note": "Geen training."}],
            "details": "Besluit: rustdag houden.\nMorgen (zo 8-11): lange rit.\nlosse regel",
        },
    }
    other = {"kind": "silent", "level": "warn", "text": "Withings synct niet."}
    page = mail_html.render(
        [record, other], translator("nl"), title="Je coach", link="https://x/#/coach"
    )
    assert "Rust houden &lt;vandaag&gt;." in page and "<vandaag>" not in page
    assert "✓ Houden" in page and ">Vandaag<" in page and ">Details<" in page
    assert ">Besluit<" in page and ">Morgen (zo 8-11)<" in page and "losse regel" in page
    assert "▲ Let op" in page and "Withings synct niet." in page
    assert 'href="https://x/#/coach"' in page and "Openen in VibeSynergy" in page


def test_alert_mail_goes_out_with_an_html_part(runtime, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(alerts, "channels", lambda settings, engine=None: {"email": True})
    monkeypatch.setattr(
        alerts,
        "collect",
        lambda rt, today, since=None: [
            alerts.Alert("system:Garmin", "warn", "Garmin: login needed.", kind="login")
        ],
    )

    def send(subject, body, channel, html=None):
        sent.append((body, html))

    alerts.check(runtime, send=send)
    body, page = sent[0]
    assert "Garmin: login needed." in body and page and "Garmin: login needed." in page


def test_a_runner_note_is_not_mailed_twice(runtime) -> None:
    # the API runner mails its own report; the morning alert leaves that note out.
    from datetime import UTC, datetime, timedelta

    from vibesynergy.store.schema import coach_decision_log, coach_run

    now = datetime.now(UTC)
    with runtime.engine.begin() as conn:
        entry = conn.execute(
            coach_decision_log.insert().values(
                subject_id=1,
                at=now,
                kind="coach",
                entry_type="morning",
                text="Rust houden.",
                meta={},
                author="coach",
            )
        ).inserted_primary_key[0]
    assert len(alerts._daily(runtime, now - timedelta(hours=1))) == 1
    with runtime.engine.begin() as conn:
        conn.execute(
            coach_run.insert().values(
                job="morning",
                run_key="k",
                for_date=now.date(),
                status="done",
                entry_id=entry,
                trigger="schedule",
                attempts=1,
                model="claude-opus-5-5",
                started_at=now,
                updated_at=now,
                turns=1,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=0.0,
            )
        )
    assert alerts._daily(runtime, now - timedelta(hours=1)) == []


def test_report_lines_stay_lines_with_bold_headings() -> None:
    """8-11: the report's lines ran together in one paragraph."""
    from vibesynergy import i18n

    text = "Alex, morgen zwemtechniek 40 minuten.\nHerstel: goed.\nLet op: niets bijzonders."
    record = {"kind": "daily_coach", "rich": {"text": text, "sessions": []}}
    page = mail_html.render([record], i18n.translator("nl"), title="Coach avond", link=None)
    assert "Alex, morgen zwemtechniek 40 minuten.</p>" in page
    assert "<b>Herstel:</b> goed.</p>" in page and "<b>Let op:</b> niets bijzonders.</p>" in page


# The week review mail (#587) ------------------------------------------------------------------

# Monday 02-11-2026 .. Sunday 08-11-2026; the review is written on the Sunday before.
REVIEW_DAY = date(2026, 11, 1)
NEXT_MONDAY = "2026-11-02"


def _progress() -> dict:
    """A synthetic week: swim behind, bike on schedule, run ahead (hours as seconds)."""

    def sport(family, goal, done, expected, state, behind=0):
        return {
            "family": family,
            "goal_s": goal * 3600,
            "done_s": done * 3600,
            "expected_s": expected * 3600,
            "state": state,
            "behind_s": behind * 3600,
        }

    return {
        "start": "2026-10-26",
        "end": "2026-11-01",
        "has_plan": True,
        "sports": [
            sport("swim", 2, 0.5, 1.5, "behind", 1),
            sport("ride", 4, 3.5, 3.5, "on_track"),
            sport("run", 3, 3, 2, "ahead"),
        ],
        "totals": {
            "goal_s": 9 * 3600,
            "done_s": 7 * 3600,
            "expected_s": 7 * 3600,
            "state": "on_track",
        },
    }


def _weekly_record() -> dict:
    return {
        "kind": "daily_coach",
        "rich": {
            "text": "Rustige week gehad, volgende week iets meer zwemmen.",
            "sessions": [
                {"title": "Rit <lang>", "decision": "keep", "date": "2026-11-07"},
                {"title": "Zwemmen", "decision": "adjust", "note": "Korter.", "date": "2026-11-03"},
            ],
            "period": {"which": "next", "start": NEXT_MONDAY, "end": "2026-11-08"},
            "progress": _progress(),
        },
    }


def test_weekly_mail_nl_titles_the_week_groups_days_and_draws_the_progress() -> None:
    page = mail_html.render(
        [_weekly_record()], translator("nl"), title="Coach weekreview", link=None
    )
    assert ">Vandaag<" not in page and ">Today<" not in page
    assert ">Volgende week<" in page and "ma 02-11-2026 \u2013 zo 08-11-2026" in page
    # per day, in date order, with weekday and dd-mm-yyyy
    assert page.index("di 03-11-2026") < page.index("za 07-11-2026")
    assert "Rit &lt;lang&gt;" in page and "<lang>" not in page
    # the progress: conclusion first, then a bar per sport, no images or scripts
    assert ">Deze week<" in page and "ma 26-10-2026 \u2013 zo 01-11-2026" in page
    assert page.index("Bijna op schema.") < page.index("Zwemmen") and "Fietsen" in page
    assert "Alleen Zwemmen loopt 1 u 00 min achter." in page
    assert 'role="img"' in page and "0,5 / 2,0 h" in page and "▲" in page
    assert "<img" not in page and "<script" not in page and "<style" not in page
    assert "<details" not in page


def test_weekly_mail_en_and_behind_conclusion() -> None:
    record = _weekly_record()
    record["rich"]["progress"]["totals"].update(state="behind", done_s=5 * 3600)
    page = mail_html.render([record], translator("en"), title="Week review", link=None)
    assert ">Today<" not in page and ">Next week<" in page and ">This week<" in page
    assert "Mon 02-11-2026 \u2013 Sun 08-11-2026" in page and "Tue 03-11-2026" in page
    assert "Behind schedule." in page and "Swim is 1 h 00 min behind" in page
    assert "0,5 / 2,0 h" in page


def test_week_progress_text_fallback_and_week_lines() -> None:
    tr = translator("en")
    lines = mail_html.progress_lines(_progress(), tr)
    assert lines[0].startswith("Almost on schedule.")
    assert "- Total: 7,0 / 9,0 h" in lines[1] and "- Swim: 0,5 / 2,0 h ▲" in lines
    assert mail_html.progress_lines({"has_plan": False, "sports": []}, tr) == []
    assert mail_html.progress_lines(None, tr) == []


def test_sport_colours_are_the_portals() -> None:
    css = (Path(mail_html.__file__).parent / "portal/static/css/semantic.css").read_text()
    light = css.split("@media", 1)[0]
    for sport, colour in mail_html.SPORT_EDGE.items():
        assert f"--sport-{sport}-border: {colour};" in light, sport


def test_daily_and_undated_sessions_keep_today() -> None:
    record = {
        "kind": "daily_coach",
        "rich": {"text": "Rust.", "sessions": [{"title": "Rustdag", "decision": "keep"}]},
    }
    for lang, word in (("nl", "Vandaag"), ("en", "Today")):
        page = mail_html.render([record], translator(lang), title="x", link=None)
        assert f">{word}<" in page and "week" not in page.lower().replace("weekreview", "")


def _weekly_entry(runtime, sessions) -> dict:
    from sqlalchemy import insert

    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.store.schema import coach_decision_log

    with runtime.engine.begin() as conn:
        ident = conn.execute(
            insert(coach_decision_log).values(
                subject_id=1,
                at=utc_now(),
                kind="coach",
                author="client:coach-runner",
                entry_type="weekly",
                for_date=REVIEW_DAY,
                text="Weekreview 2026-W44\n\nRustige week.",
                meta={"sessions": sessions},
            )
        ).inserted_primary_key[0]
    return {
        "id": ident,
        "for_date": REVIEW_DAY,
        "text": "Weekreview 2026-W44\n\nRustige week.",
        "meta": {"sessions": sessions},
    }


def test_weekly_report_mail_has_period_progress_and_text_fallback(runtime, monkeypatch) -> None:
    from vibesynergy.coach_runner import report
    from vibesynergy.query import week_progress

    asked = []

    def fake(engine, monday, today, **kw):
        asked.append((monday, today))
        return _progress()

    monkeypatch.setattr(week_progress, "week_progress", fake)
    sessions = [{"title": "Zwemmen", "decision": "keep", "date": "2026-11-03"}]
    entry = _weekly_entry(runtime, sessions)
    for lang, heading, span in (
        ("nl", ">Volgende week<", "ma 02-11-2026 \u2013 zo 08-11-2026"),
        ("en", ">Next week<", "Mon 02-11-2026 \u2013 Sun 08-11-2026"),
    ):
        monkeypatch.setattr(report, "language", lambda settings, lang=lang: lang)
        week = report.week_parts(runtime, "weekly", entry, REVIEW_DAY)
        assert week["period"] == {"which": "next", "start": NEXT_MONDAY, "end": "2026-11-08"}
        page = report.html(runtime, "Coach", entry, None, "", week)
        assert ">Vandaag<" not in page and ">Today<" not in page
        assert heading in page and span in page and 'role="img"' in page
        text = report.body(runtime, entry, None, "", week)
        assert "0,5 / 2,0 h" in text
        assert span in text and "03-11-2026" in text
    # the progress is the query layer's, for the week reviewed (Monday 26-10-2026)
    assert asked[0] == (date(2026, 10, 26), REVIEW_DAY)


def test_week_parts_dated_in_the_reviewed_week_say_this_week_and_daily_has_none(
    runtime, monkeypatch
) -> None:
    from vibesynergy.coach_runner import report
    from vibesynergy.query import week_progress

    monkeypatch.setattr(week_progress, "week_progress", lambda *a, **k: _progress())
    entry = _weekly_entry(runtime, [{"title": "Rit", "decision": "done", "date": "2026-10-28"}])
    assert report.week_parts(runtime, "weekly", entry, REVIEW_DAY)["period"]["which"] == "this"
    assert report.week_parts(runtime, "morning", entry, REVIEW_DAY) is None
    # a failing progress query leaves the chart out, not the mail
    monkeypatch.setattr(
        week_progress, "week_progress", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
    )
    assert report.week_parts(runtime, "weekly", entry, REVIEW_DAY)["progress"] is None


def test_clean_sessions_keeps_a_valid_date_and_refuses_a_bad_one() -> None:
    import pytest

    from vibesynergy.query import coach_workouts

    rows = coach_workouts.clean_sessions([{"title": "A", "decision": "keep", "date": "2026-11-03"}])
    assert rows == [{"title": "A", "decision": "keep", "date": "2026-11-03"}]
    with pytest.raises(ValueError):
        coach_workouts.clean_sessions([{"title": "A", "decision": "keep", "date": "3-11"}])
