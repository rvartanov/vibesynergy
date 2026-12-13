"""The coach and alert mail as HTML."""

from __future__ import annotations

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


WEEK_REVIEW = """Weekreview 2026-W01

Made-up athlete, the week went to plan; the coming week stays as it is.

## Week:
- Cycling: 4h05 of 5h planned
- Running: **3h37** of 3h52

## Recovery:
- Good. Resting heart rate normal.

## Watch out:
! Keep Monday easy: Sunday's race is the only hard day."""


def test_week_review_markdown_becomes_headings_lists_and_attention() -> None:
    record = {"kind": "daily_coach", "rich": {"text": WEEK_REVIEW, "sessions": []}}
    out = mail_html.render([record], translator("nl"), title="Week", link=None)
    assert "##" not in out and "**" not in out and "\n- " not in out
    assert ">Week</h3>" in out and ">Watch out</h3>" in out
    assert '<li style="margin:2px 0">Cycling: 4h05 of 5h planned</li>' in out
    assert "Let op" in out and "Keep Monday easy" in out


def test_week_review_lists_the_coming_week_and_the_bars() -> None:
    progress = {
        "has_plan": True,
        "totals": {"goal_s": 36000, "done_s": 27000, "state": "behind"},
        "sports": [
            {"family": "ride", "goal_s": 18000, "done_s": 14700, "state": "on_track"},
            {"family": "run", "goal_s": 13920, "done_s": 13020, "state": "ahead"},
            {"family": "walk", "goal_s": 0, "done_s": 3600},
        ],
    }
    record = {
        "kind": "daily_coach",
        "rich": {
            "text": "Made-up review.",
            "sessions": [{"decision": "keep", "title": "Easy run"}],
            "sessions_title": "Komende week",
            "progress": progress,
            "progress_title": "Deze week",
        },
    }
    out = mail_html.render([record], translator("nl"), title="Week", link=None)
    assert ">Komende week</h3>" in out and ">Vandaag</h3>" not in out
    assert ">Deze week</h3>" in out and "Fietsen" in out and "Hardlopen" in out
    assert "Wandelen" not in out  # nothing planned for it
    assert "7,5 / 10,0 h" in out and 'width="75%"' in out
    assert "achter op schema" in out


def test_other_reports_keep_today() -> None:
    record = {
        "kind": "daily_coach",
        "rich": {"text": "x", "sessions": [{"decision": "keep", "title": "Run"}]},
    }
    assert ">Vandaag</h3>" in mail_html.render([record], translator("nl"), title="t", link=None)
